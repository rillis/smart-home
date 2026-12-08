import atexit
import ipaddress
import json
import logging
from datetime import timedelta

from flask import Flask, jsonify, render_template, request

from . import atalhos
from .automacao import Automacao, RegraInvalida, validar
from .config import Config
from .descoberta import Descoberta
from .local import CanalInexistente, Controle, ErroDispositivo, ip_efetivo
from .monitor import Monitor
from .nuvem import NOMES_TIPO, TIPOS, ErroNuvem, sincronizar, tipo_padrao
from .store import Store

logging.basicConfig(level=logging.WARNING, format='%(asctime)s %(levelname)s %(name)s: %(message)s')


def _publico(dev):
    """Dispositivo sem a chave local."""
    return {
        'id': dev['id'],
        'nome': dev.get('apelido') or dev.get('nome'),
        'nome_nuvem': dev.get('nome'),
        'produto': dev.get('produto'),
        'categoria': dev.get('categoria'),
        'ip': ip_efetivo(dev),
        'ip_manual': dev.get('ip_manual') or '',
        'versao': dev.get('versao'),
        'tem_medicao': bool(dev.get('medidas')),
        'visto_em': dev.get('visto_em'),
        'canais': [_canal_publico(dev, c) for c in dev.get('canais', [])],
    }


def _canal_publico(dev, c):
    tipo = c.get('tipo') or tipo_padrao(dev.get('categoria'))
    proprio = c.get('nome') or ''
    # nome: o que mostrar (o próprio ou o do tipo); nome_proprio: o que foi definido, vazio se nenhum
    return {'dp': c['dp'], 'nome': proprio or NOMES_TIPO.get(tipo, tipo), 'nome_proprio': proprio, 'tipo': tipo}


def _ligado(dados):
    acao = (dados or {}).get('acao')
    if acao in ('ligar', 'desligar'):
        return acao == 'ligar'
    if isinstance((dados or {}).get('ligado'), bool):
        return dados['ligado']
    return None


def create_app(config=None, controle=None, iniciar_threads=True):
    config = config or Config.do_ambiente()
    store = Store(config.pasta_dados)
    controle = controle or Controle(store)
    monitor = Monitor(store, controle)
    automacao = Automacao(store, controle, monitor)

    app = Flask(__name__)
    app.json.ensure_ascii = False
    app.config.update(STORE=store, CONTROLE=controle, MONITOR=monitor, AUTOMACAO=automacao, SMART_CONFIG=config)

    if iniciar_threads:
        Descoberta(store).start()
        controle.iniciar()
        monitor.start()
        atexit.register(monitor.gravar_consumo)  # não perder o último minuto de consumo ao reiniciar
        automacao.start()

    def erro(msg, status):
        return jsonify({'erro': msg}), status

    @app.get('/health')
    def health():
        return jsonify({'status': 'ok'})

    @app.get('/')
    def index():
        return render_template('index.html')

    @app.get('/tablet')
    def tablet():
        return render_template('tablet.html')

    @app.get('/tablet.webmanifest')
    def manifesto_tablet():
        # "adicionar à tela inicial" abre direto em tela cheia, na horizontal
        return app.response_class(json.dumps({
            'name': 'Casa', 'short_name': 'Casa', 'start_url': '/tablet', 'scope': '/tablet',
            'display': 'fullscreen', 'orientation': 'landscape',
            'background_color': '#030712', 'theme_color': '#030712',
        }, ensure_ascii=False), mimetype='application/manifest+json')

    # dispositivos

    def _lista(ao_vivo=False, com_estado=True):
        devs = store.dispositivos()
        saida = [_publico(d) for d in devs.values()]
        if com_estado:
            estados = monitor.ler(list(devs)) if ao_vivo else monitor.estados(list(devs))
            eventos = store.historico()
            for d in saida:
                d['estado'] = estados.get(d['id'])
                d['quedas'] = monitor.resumo_quedas(d['id'], eventos)
        saida.sort(key=lambda d: (d['nome'] or '').lower())
        return jsonify({'dispositivos': saida, 'tipos': [{'id': t, 'nome': NOMES_TIPO[t]} for t in TIPOS],
                        'nuvem_configurada': config.nuvem_configurada})

    @app.get('/api/dispositivos')
    def listar():
        # estado do cache da leitura central; ?ao_vivo=1 lê na hora, ?estado=0 não traz estado
        return _lista(ao_vivo=request.args.get('ao_vivo') == '1', com_estado=request.args.get('estado') != '0')

    @app.post('/api/atualizar')
    def atualizar():
        return _lista(ao_vivo=True)

    @app.get('/api/dispositivos/<dev_id>')
    def detalhe(dev_id):
        dev = store.dispositivo(dev_id)
        if dev is None:
            return erro('dispositivo não encontrado', 404)
        d = _publico(dev)
        d['estado'] = (monitor.ler([dev_id]) if request.args.get('ao_vivo') == '1' else monitor.estados([dev_id]))[dev_id]
        d['quedas'] = monitor.resumo_quedas(dev_id)
        return jsonify(d)

    @app.get('/api/historico')
    def historico():
        eventos = store.historico()
        dev_id = request.args.get('dispositivo')
        if dev_id:
            eventos = [e for e in eventos if e['dispositivo'] == dev_id]
        try:
            limite = max(1, min(500, int(request.args.get('limite', 50))))
        except ValueError:
            limite = 50
        return jsonify({'eventos': list(reversed(eventos))[:limite]})

    @app.get('/api/diagnostico')
    def diagnostico():
        # quantas vezes cada conexão foi aberta desde o início do serviço
        nomes = {i: (d.get('apelido') or d.get('nome')) for i, d in store.dispositivos().items()}
        return jsonify({nomes.get(i, i): v for i, v in controle.diagnostico().items()})

    @app.delete('/api/historico')
    def zerar_historico():
        apagados = len(store.historico())
        store.salvar_historico([])
        return jsonify({'apagados': apagados})

    @app.patch('/api/dispositivos/<dev_id>')
    def renomear(dev_id):
        dados = request.get_json(silent=True) or {}
        # canais: {"1": "Luz"} ou {"1": {"nome": "Luz", "tipo": "luz"}}
        mudancas = {}
        for dp, valor in (dados.get('canais') or {}).items():
            m = valor if isinstance(valor, dict) else {'nome': valor}
            if m.get('tipo') is not None and m['tipo'] not in TIPOS:
                return erro(f'tipo inválido: use {", ".join(TIPOS)}', 400)
            mudancas[str(dp)] = m
        if 'ip_manual' in dados:
            ip = str(dados['ip_manual'] or '').strip()
            if ip:
                try:
                    if ipaddress.ip_address(ip).version != 4:
                        raise ValueError
                except ValueError:
                    return erro('IP inválido: use o formato 0.0.0.0', 400)

        def aplicar(dev):
            if 'ip_manual' in dados:
                dev['ip_manual'] = str(dados['ip_manual'] or '').strip()
            if 'nome' in dados:
                dev['apelido'] = str(dados['nome'] or '').strip()[:60]
            for c in dev.get('canais', []):
                m = mudancas.get(c['dp'])
                if not m:
                    continue
                if 'nome' in m:  # vazio apaga o nome e o painel passa a mostrar o do tipo
                    c['nome'] = str(m['nome'] or '').strip()[:60]
                if m.get('tipo'):
                    c['tipo'] = m['tipo']

        dev = store.alterar_dispositivo(dev_id, aplicar)
        if dev is None:
            return erro('dispositivo não encontrado', 404)
        return jsonify(_publico(dev))

    @app.post('/api/dispositivos/<dev_id>/canais/<dp>')
    def acionar(dev_id, dp):
        if store.dispositivo(dev_id) is None:
            return erro('dispositivo não encontrado', 404)
        dados = request.get_json(silent=True) or {}
        ligado = _ligado(dados)
        if ligado is None and dados.get('acao') == 'alternar':
            atual = monitor.estado(dev_id)
            if not atual or not atual['online']:
                atual = monitor.ler([dev_id])[dev_id]
            if not atual['online']:
                return erro(atual['erro'] or 'fora do ar', 502)
            ligado = not atual['canais'].get(dp)
        if ligado is None:
            return erro('envie {"acao": "ligar" | "desligar" | "alternar"} ou {"ligado": true|false}', 400)
        try:
            leitura = controle.definir(dev_id, dp, ligado)
        except CanalInexistente as e:
            return erro(str(e), 404)
        except ErroDispositivo as e:
            monitor.apos_falha(dev_id, str(e))
            return erro(str(e), 502)
        return jsonify(monitor.apos_comando(dev_id, leitura))

    @app.post('/api/sincronizar')
    def sincronizar_nuvem():
        try:
            return jsonify(sincronizar(store, config))
        except ErroNuvem as e:
            return erro(str(e), 502)

    # automação

    def _regras_com_resultado():
        return [dict(r, ultima=automacao.ultimas.get(r['id'])) for r in store.regras()]

    @app.get('/api/regras')
    def regras():
        return jsonify({'regras': _regras_com_resultado()})

    @app.post('/api/regras')
    def criar_regra():
        dados = dict(request.get_json(silent=True) or {})
        dados.pop('id', None)
        try:
            regra = validar(dados, store)
        except RegraInvalida as e:
            return erro(str(e), 400)
        store.salvar_regras(store.regras() + [regra])
        return jsonify(regra), 201

    @app.put('/api/regras/<regra_id>')
    def editar_regra(regra_id):
        lista = store.regras()
        atual = next((r for r in lista if r['id'] == regra_id), None)
        if atual is None:
            return erro('regra não encontrada', 404)
        dados = dict(atual, **(request.get_json(silent=True) or {}), id=regra_id)
        try:
            regra = validar(dados, store)
        except RegraInvalida as e:
            return erro(str(e), 400)
        store.salvar_regras([regra if r['id'] == regra_id else r for r in lista])
        return jsonify(regra)

    @app.delete('/api/regras/<regra_id>')
    def apagar_regra(regra_id):
        lista = store.regras()
        resto = [r for r in lista if r['id'] != regra_id]
        if len(resto) == len(lista):
            return erro('regra não encontrada', 404)
        store.salvar_regras(resto)
        return '', 204

    @app.post('/api/regras/<regra_id>/executar')
    def executar_regra(regra_id):
        regra = next((r for r in store.regras() if r['id'] == regra_id), None)
        if regra is None:
            return erro('regra não encontrada', 404)
        return jsonify(automacao.executar(regra))

    # consumo e tarifa

    @app.get('/api/config')
    def ler_config():
        return jsonify({'tarifa_kwh': store.config().get('tarifa_kwh', 0)})

    @app.put('/api/config')
    def salvar_config():
        dados = request.get_json(silent=True) or {}
        cfg = store.config()
        if 'tarifa_kwh' in dados:
            try:
                tarifa = float(str(dados['tarifa_kwh']).replace(',', '.'))
            except (TypeError, ValueError):
                return erro('tarifa inválida: use um número, ex.: 0,95', 400)
            if not 0 <= tarifa <= 100:
                return erro('tarifa fora do intervalo (0 a 100 por kWh)', 400)
            cfg['tarifa_kwh'] = round(tarifa, 4)
        store.salvar_config(cfg)
        return jsonify({'tarifa_kwh': cfg.get('tarifa_kwh', 0)})

    @app.get('/api/consumo/<dev_id>')
    def consumo(dev_id):
        dev = store.dispositivo(dev_id)
        if dev is None:
            return erro('dispositivo não encontrado', 404)
        try:
            n = max(1, min(90, int(request.args.get('dias', 30))))
        except ValueError:
            n = 30
        por_dia = monitor.consumo_por_dia(dev_id)
        hoje = monitor.relogio().date()
        tarifa = float(store.config().get('tarifa_kwh', 0) or 0)
        dias = []
        for i in range(n - 1, -1, -1):
            dia = (hoje - timedelta(days=i)).isoformat()
            if dia in por_dia:
                kwh = round(por_dia[dia] / 1000, 3)
                dias.append({'dia': dia, 'kwh': kwh, 'custo': round(kwh * tarifa, 2), 'parcial': i == 0})
        total = round(sum(d['kwh'] for d in dias), 3)
        completos = [d['kwh'] for d in dias if not d['parcial']]
        # média só com dias inteiros; se ainda não houver nenhum, usa o de hoje (parcial)
        media = round(sum(completos) / len(completos), 3) if completos else (dias[-1]['kwh'] if dias else 0)
        return jsonify({
            'dispositivo': dev_id, 'tarifa_kwh': tarifa, 'dias': dias,
            'total_kwh': total, 'total_custo': round(sum(d['custo'] for d in dias), 2),  # bate com a soma da tabela
            'media_kwh': media, 'media_so_parcial': not completos,
            'projecao_30_kwh': round(media * 30, 1), 'projecao_30_custo': round(media * 30 * tarifa, 2),
        })

    # atalhos

    def _atalho_publico(a):
        return dict(a, alvos=atalhos.resolver(a, store))

    @app.get('/api/atalhos')
    def listar_atalhos():
        return jsonify({'atalhos': [_atalho_publico(a) for a in store.atalhos()]})

    @app.post('/api/atalhos/previa')
    def previa_atalho():
        # quais botões a regra pega, sem salvar (para o modal mostrar enquanto edita)
        try:
            regra = atalhos.normalizar_regra(request.get_json(silent=True) or {})
        except atalhos.AtalhoInvalido as e:
            return erro(str(e), 400)
        return jsonify({'alvos': atalhos.resolver(regra, store)})

    @app.post('/api/atalhos')
    def criar_atalho():
        dados = dict(request.get_json(silent=True) or {})
        dados.pop('id', None)
        try:
            a = atalhos.validar(dados, store)
        except atalhos.AtalhoInvalido as e:
            return erro(str(e), 400)
        store.salvar_atalhos(store.atalhos() + [a])
        return jsonify(_atalho_publico(a)), 201

    @app.put('/api/atalhos/<atalho_id>')
    def editar_atalho(atalho_id):
        lista = store.atalhos()
        atual = next((a for a in lista if a['id'] == atalho_id), None)
        if atual is None:
            return erro('atalho não encontrado', 404)
        dados = dict(atual, **(request.get_json(silent=True) or {}), id=atalho_id)
        try:
            a = atalhos.validar(dados, store)
        except atalhos.AtalhoInvalido as e:
            return erro(str(e), 400)
        store.salvar_atalhos([a if x['id'] == atalho_id else x for x in lista])
        return jsonify(_atalho_publico(a))

    @app.delete('/api/atalhos/<atalho_id>')
    def apagar_atalho(atalho_id):
        lista = store.atalhos()
        resto = [a for a in lista if a['id'] != atalho_id]
        if len(resto) == len(lista):
            return erro('atalho não encontrado', 404)
        store.salvar_atalhos(resto)
        return '', 204

    @app.post('/api/atalhos/<atalho_id>/executar')
    def executar_atalho(atalho_id):
        a = next((x for x in store.atalhos() if x['id'] == atalho_id), None)
        if a is None:
            return erro('atalho não encontrado', 404)
        return jsonify(atalhos.executar(a, store, controle, monitor))

    return app
