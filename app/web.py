import logging

from flask import Flask, jsonify, render_template, request

from .automacao import Automacao, RegraInvalida, validar
from .config import Config
from .descoberta import Descoberta
from .local import CanalInexistente, Controle, ErroDispositivo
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
        'ip': dev.get('ip'),
        'versao': dev.get('versao'),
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
        monitor.start()
        automacao.start()

    def erro(msg, status):
        return jsonify({'erro': msg}), status

    @app.get('/health')
    def health():
        return jsonify({'status': 'ok'})

    @app.get('/')
    def index():
        return render_template('index.html')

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

        def aplicar(dev):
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

    return app
