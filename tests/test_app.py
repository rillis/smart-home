from datetime import datetime, timedelta

import pytest

from app.automacao import Automacao, regras_do_minuto
from app.config import Config
from app.local import Conexao, Controle
from app.monitor import LIMITE_INSTAVEL, Monitor
from app.nuvem import sincronizar
from app.store import Store
from app.web import create_app

DEV_ID = 'eb0000000000000000abcd'


class DispositivoFalso:
    def __init__(self, estados, online=True):
        self.estados = estados
        self.online = online
        self.mensagens = []   # o que o dispositivo "envia" sozinho (ex.: botão da parede)
        self.heartbeats = 0
        self.fechado = False

    def receive(self):
        if not self.online:
            return {'Error': 'Network Error: Device Unreachable', 'Err': '905'}
        return self.mensagens.pop(0) if self.mensagens else None

    def heartbeat(self, nowait=True):
        self.heartbeats += 1

    def close(self):
        self.fechado = True

    def status(self):
        if not self.online:
            return {'Error': 'Network Error: Device Unreachable', 'Err': '905'}
        return {'dps': dict(self.estados)}

    def set_value(self, dp, valor):
        if not self.online:
            return {'Error': 'Network Error: Device Unreachable', 'Err': '905'}
        self.estados[str(dp)] = valor
        return {'dps': {str(dp): valor}}


class NuvemFalsa:
    def __init__(self, lista):
        self.lista = lista

    def getdevices(self, verbose=False):
        return self.lista

    def getmapping(self, produto, dev_id):
        return {
            '1': {'code': 'switch_1', 'type': 'Boolean'},
            '2': {'code': 'switch_2', 'type': 'Boolean'},
            '7': {'code': 'countdown_1', 'type': 'Integer'},
            '16': {'code': 'switch_backlight', 'type': 'Boolean'},
        }


def dispositivo_base(**extra):
    d = {
        'id': DEV_ID, 'nome': 'Sala', 'apelido': '', 'chave': 'chave-local', 'categoria': 'kg',
        'produto': 'Interruptor', 'mac': '', 'ip': '10.0.0.50', 'versao': '3.4', 'visto_em': None,
        'canais': [{'dp': '1', 'codigo': 'switch_1', 'nome': ''},
                   {'dp': '2', 'codigo': 'switch_2', 'nome': ''}],
    }
    d.update(extra)
    return d


@pytest.fixture
def ambiente(tmp_path):
    store = Store(tmp_path)
    store.salvar_dispositivos({DEV_ID: dispositivo_base()})
    falso = DispositivoFalso({'1': False, '2': True, '16': True})
    controle = Controle(store, fabrica=lambda dev: falso)
    config = Config(pasta_dados=str(tmp_path))
    app = create_app(config=config, controle=controle, iniciar_threads=False)
    return app.test_client(), store, falso


def test_lista_sem_chave_e_com_estado(ambiente):
    cliente, _, _ = ambiente
    r = cliente.get('/api/dispositivos').get_json()
    d = r['dispositivos'][0]
    assert 'chave' not in d
    assert d['estado']['status'] == 'online' and d['estado']['canais'] == {'1': False, '2': True}
    assert d['quedas'] == {'hoje': 0, 'ultima': None}


def test_liga_desliga_e_alterna(ambiente):
    cliente, _, falso = ambiente
    r = cliente.post(f'/api/dispositivos/{DEV_ID}/canais/1', json={'acao': 'ligar'})
    assert r.status_code == 200 and r.get_json()['canais']['1'] is True
    cliente.post(f'/api/dispositivos/{DEV_ID}/canais/2', json={'ligado': False})
    assert falso.estados['2'] is False
    cliente.post(f'/api/dispositivos/{DEV_ID}/canais/2', json={'acao': 'alternar'})
    assert falso.estados['2'] is True


def test_nao_mexe_em_dp_que_nao_e_botao(ambiente):
    cliente, _, falso = ambiente
    r = cliente.post(f'/api/dispositivos/{DEV_ID}/canais/16', json={'acao': 'desligar'})
    assert r.status_code == 404
    assert falso.estados['16'] is True


def test_erros_de_entrada(ambiente):
    cliente, _, _ = ambiente
    assert cliente.post('/api/dispositivos/xyz/canais/1', json={'acao': 'ligar'}).status_code == 404
    assert cliente.post(f'/api/dispositivos/{DEV_ID}/canais/1', json={}).status_code == 400


def test_dispositivo_fora_do_ar(ambiente):
    cliente, _, falso = ambiente
    falso.online = False
    d = cliente.get('/api/dispositivos').get_json()['dispositivos'][0]
    assert d['estado']['online'] is False
    assert cliente.post(f'/api/dispositivos/{DEV_ID}/canais/1', json={'acao': 'ligar'}).status_code == 502


def test_dispositivo_sem_ip(tmp_path):
    store = Store(tmp_path)
    store.salvar_dispositivos({DEV_ID: dispositivo_base(ip='')})
    est = Controle(store, fabrica=lambda dev: pytest.fail('não deveria conectar')).estado(DEV_ID)
    assert est['online'] is False and 'IP' in est['erro']


def test_renomear(ambiente):
    cliente, store, _ = ambiente
    r = cliente.patch(f'/api/dispositivos/{DEV_ID}', json={'nome': 'Escritório', 'canais': {'2': 'LED'}})
    assert r.get_json()['nome'] == 'Escritório'
    assert store.dispositivo(DEV_ID)['canais'][1]['nome'] == 'LED'


def test_tipo_dos_botoes(ambiente):
    cliente, store, _ = ambiente
    r = cliente.get('/api/dispositivos?estado=0').get_json()
    assert {'id': 'tomada', 'nome': 'Tomada'} in r['tipos']
    assert [c['tipo'] for c in r['dispositivos'][0]['canais']] == ['luz', 'luz']  # padrão de interruptor (kg)
    r = cliente.patch(f'/api/dispositivos/{DEV_ID}', json={'canais': {'2': {'nome': 'LED', 'tipo': 'led'}}})
    assert r.get_json()['canais'][1] == {'dp': '2', 'nome': 'LED', 'nome_proprio': 'LED', 'tipo': 'led'}
    assert cliente.patch(f'/api/dispositivos/{DEV_ID}', json={'canais': {'1': {'tipo': 'foguete'}}}).status_code == 400
    assert store.dispositivo(DEV_ID)['canais'][0].get('tipo') is None  # o PATCH inválido não gravou nada


def test_sincronizar_mantem_dados_locais(tmp_path):
    store = Store(tmp_path)
    store.salvar_dispositivos({
        DEV_ID: dispositivo_base(apelido='Escritório',
                                 canais=[{'dp': '1', 'codigo': 'switch_1', 'nome': 'Luz', 'tipo': 'led'}]),
        'eb_antigo': dispositivo_base(id='eb_antigo', nome='Antigo'),
    })
    nuvem = NuvemFalsa([
        {'id': DEV_ID, 'name': 'Sala nuvem', 'key': 'nova-chave', 'category': 'kg', 'product_name': 'X'},
        {'id': 'eb_novo', 'name': 'Novo', 'key': 'k2', 'category': 'kg'},
        {'id': 'sub1', 'name': 'Sensor', 'key': 'k3', 'sub': True},
    ])
    resumo = sincronizar(store, Config(), nuvem=nuvem)
    assert resumo == {'novos': ['Novo'], 'atualizados': ['Sala nuvem'], 'removidos': ['Antigo'], 'ignorados': ['Sensor']}
    d = store.dispositivo(DEV_ID)
    assert d['chave'] == 'nova-chave' and d['ip'] == '10.0.0.50' and d['apelido'] == 'Escritório'
    assert [(c['dp'], c['nome'], c['tipo']) for c in d['canais']] == [('1', 'Luz', 'led'), ('2', '', 'luz')]


def test_atualizar_rede(tmp_path):
    store = Store(tmp_path)
    store.salvar_dispositivos({DEV_ID: dispositivo_base(ip='', versao='')})
    assert store.atualizar_rede(DEV_ID, '10.0.0.9', '3.5') is True
    assert store.atualizar_rede(DEV_ID, '10.0.0.9', '3.5') is False
    assert store.atualizar_rede('desconhecido', '10.0.0.8', '3.4') is False
    assert store.dispositivo(DEV_ID)['versao'] == '3.5'


def test_regras_crud_e_validacao(ambiente):
    cliente, _, _ = ambiente
    base = {'dispositivo': DEV_ID, 'dp': '2', 'acao': 'ligar', 'hora': '18:30', 'dias': [0, 1, 2, 3, 4]}
    assert cliente.post('/api/regras', json=dict(base, hora='25:00')).status_code == 400
    assert cliente.post('/api/regras', json=dict(base, dp='16')).status_code == 400
    assert cliente.post('/api/regras', json=dict(base, dias=[7])).status_code == 400
    r = cliente.post('/api/regras', json=base)
    assert r.status_code == 201
    rid = r.get_json()['id']
    assert cliente.put(f'/api/regras/{rid}', json={'ativa': False}).get_json()['ativa'] is False
    assert cliente.get('/api/regras').get_json()['regras'][0]['hora'] == '18:30'
    assert cliente.delete(f'/api/regras/{rid}').status_code == 204
    assert cliente.get('/api/regras').get_json()['regras'] == []


def test_regras_do_minuto():
    regras = [
        {'id': 'a', 'ativa': True, 'hora': '18:30', 'dias': [0]},
        {'id': 'b', 'ativa': False, 'hora': '18:30', 'dias': [0]},
        {'id': 'c', 'ativa': True, 'hora': '18:30', 'dias': [1]},
        {'id': 'd', 'ativa': True, 'hora': '18:31', 'dias': [0]},
    ]
    segunda = datetime(2026, 11, 30, 18, 30)  # 2026-11-30 é segunda-feira
    assert [r['id'] for r in regras_do_minuto(regras, segunda)] == ['a']


def test_automacao_executa(ambiente):
    cliente, store, falso = ambiente
    regra = cliente.post('/api/regras', json={
        'dispositivo': DEV_ID, 'dp': '1', 'acao': 'ligar', 'hora': '18:30', 'dias': [0]}).get_json()
    auto = Automacao(store, Controle(store, fabrica=lambda dev: falso))
    auto.processar(datetime(2026, 11, 30, 18, 30))
    assert falso.estados['1'] is True
    assert auto.ultimas[regra['id']]['ok'] is True


def test_nome_do_botao_opcional(ambiente):
    cliente, store, _ = ambiente
    canais = cliente.get('/api/dispositivos?estado=0').get_json()['dispositivos'][0]['canais']
    assert canais[0] == {'dp': '1', 'nome': 'Luz', 'nome_proprio': '', 'tipo': 'luz'}  # sem nome: o do tipo
    cliente.patch(f'/api/dispositivos/{DEV_ID}', json={'canais': {'1': {'nome': 'Lustre', 'tipo': 'luz'}}})
    r = cliente.patch(f'/api/dispositivos/{DEV_ID}', json={'canais': {'1': {'nome': '', 'tipo': 'tomada'}}})
    assert r.get_json()['canais'][0] == {'dp': '1', 'nome': 'Tomada', 'nome_proprio': '', 'tipo': 'tomada'}
    assert store.dispositivo(DEV_ID)['canais'][0]['nome'] == ''


class ContadorFalso(DispositivoFalso):
    leituras = 0

    def status(self):
        ContadorFalso.leituras += 1
        return super().status()


def test_lista_usa_o_cache(tmp_path):
    store = Store(tmp_path)
    store.salvar_dispositivos({DEV_ID: dispositivo_base()})
    falso = ContadorFalso({'1': False, '2': False})
    ContadorFalso.leituras = 0
    app = create_app(config=Config(pasta_dados=str(tmp_path)),
                     controle=Controle(store, fabrica=lambda dev: falso), iniciar_threads=False)
    c = app.test_client()
    for _ in range(5):
        c.get('/api/dispositivos')
    assert ContadorFalso.leituras == 1  # só a primeira leitura vai ao dispositivo
    c.post('/api/atualizar')
    assert ContadorFalso.leituras == 2
    r = c.post(f'/api/dispositivos/{DEV_ID}/canais/1', json={'acao': 'ligar'}).get_json()
    assert r['status'] == 'online' and r['canais']['1'] is True
    assert c.get('/api/dispositivos').get_json()['dispositivos'][0]['estado']['canais']['1'] is True


def test_instavel_offline_e_historico(tmp_path):
    store = Store(tmp_path)
    store.salvar_dispositivos({DEV_ID: dispositivo_base()})
    falso = DispositivoFalso({'1': True, '2': False})
    t = [datetime(2026, 11, 30, 21, 0, 0)]
    mon = Monitor(store, Controle(store, fabrica=lambda dev: falso), relogio=lambda: t[0])
    assert mon.ler()[DEV_ID]['status'] == 'online'

    falso.online = False
    t[0] += timedelta(seconds=5)
    e = mon.ler()[DEV_ID]
    assert e['status'] == 'instavel' and e['canais'] == {'1': True, '2': False}  # mantém o último estado
    t[0] += timedelta(seconds=LIMITE_INSTAVEL - 10)
    assert mon.ler()[DEV_ID]['status'] == 'instavel'
    t[0] += timedelta(seconds=15)
    e = mon.ler()[DEV_ID]
    assert e['status'] == 'offline' and e['fora_desde'] == '2026-11-30T21:00:05'
    ev = store.historico()
    assert len(ev) == 1 and ev[0]['fim'] is None and 'Unreachable' in ev[0]['erro']

    falso.online = True
    t[0] += timedelta(seconds=10)
    assert mon.ler()[DEV_ID]['status'] == 'online'
    ev = store.historico()
    assert ev[0]['fim'] and ev[0]['segundos'] == 75
    assert mon.resumo_quedas(DEV_ID)['hoje'] == 1


def test_nunca_online_nao_conta_queda(tmp_path):
    store = Store(tmp_path)
    store.salvar_dispositivos({DEV_ID: dispositivo_base()})
    falso = DispositivoFalso({'1': True}, online=False)
    mon = Monitor(store, Controle(store, fabrica=lambda dev: falso))
    assert mon.ler()[DEV_ID]['status'] == 'offline'
    falso.online = True
    mon.ler()
    assert store.historico() == []


def test_historico_api(ambiente):
    cliente, store, _ = ambiente
    store.salvar_historico([
        {'dispositivo': DEV_ID, 'inicio': '2026-11-30T10:00:00', 'fim': '2026-11-30T10:02:00', 'segundos': 120, 'erro': 'x'},
        {'dispositivo': 'outro', 'inicio': '2026-11-30T11:00:00', 'fim': None, 'erro': 'y'},
    ])
    ev = cliente.get(f'/api/historico?dispositivo={DEV_ID}').get_json()['eventos']
    assert [e['inicio'] for e in ev] == ['2026-11-30T10:00:00']
    assert len(cliente.get('/api/historico').get_json()['eventos']) == 2


def test_zerar_historico(ambiente):
    cliente, store, _ = ambiente
    store.salvar_historico([
        {'dispositivo': DEV_ID, 'inicio': '2026-11-30T10:00:00', 'fim': '2026-11-30T10:02:00', 'segundos': 120, 'erro': 'x'},
        {'dispositivo': 'outro', 'inicio': '2026-11-30T11:00:00', 'fim': None, 'erro': 'y'},
    ])
    assert cliente.delete('/api/historico').get_json() == {'apagados': 2}
    assert store.historico() == []
    assert cliente.get('/api/historico').get_json()['eventos'] == []
    assert cliente.delete('/api/historico').get_json() == {'apagados': 0}


def _conexao(falso, **dev):
    abertas = []

    def fabrica(d):
        abertas.append(d['id'])
        return falso
    return Conexao(dispositivo_base(**dev), fabrica), abertas


def test_conexao_persistente_abre_uma_vez(monkeypatch):
    falso = DispositivoFalso({'1': False, '2': False})
    c, abertas = _conexao(falso)
    relogio = [1000.0]
    monkeypatch.setattr('app.local.time.monotonic', lambda: relogio[0])
    assert c.ciclo() == 'conectou' and c.online
    for _ in range(10):
        relogio[0] += 5
        assert c.ciclo() == 'ok'
    assert abertas == [DEV_ID]          # uma conexão só, reaproveitada em todas as voltas
    assert falso.heartbeats >= 2        # e mantida viva por heartbeat


def test_conexao_recebe_mudanca_da_parede():
    falso = DispositivoFalso({'1': False, '2': False})
    c, _ = _conexao(falso)
    c.ciclo()
    falso.mensagens.append({'dps': {'1': True}})   # alguém apertou o botão na parede
    c.ciclo()
    assert c.snapshot()['canais'] == {'1': True, '2': False}


def test_conexao_espera_antes_de_reconectar(monkeypatch):
    falso = DispositivoFalso({'1': False})
    c, abertas = _conexao(falso)
    relogio = [1000.0]
    monkeypatch.setattr('app.local.time.monotonic', lambda: relogio[0])
    c.ciclo()
    falso.online = False
    assert c.ciclo() == 'caiu' and not c.online and falso.fechado
    falso.online = True
    for _ in range(3):                 # dentro da espera: não reconecta
        relogio[0] += 1
        assert c.ciclo() == 'esperando'
    relogio[0] += Conexao.ESPERAS[0]
    assert c.ciclo() == 'conectou' and c.online
    assert len(abertas) == 2


def test_comando_pela_conexao_aberta():
    falso = DispositivoFalso({'1': False, '2': False})
    c, abertas = _conexao(falso)
    c.ciclo()
    assert c.comando('2', True)['canais'] == {'1': False, '2': True}
    assert abertas == [DEV_ID]


# ---------- atalhos ----------

SALA, QUARTO = 'eb00000000000000sala01', 'eb0000000000000quarto1'


@pytest.fixture
def casa(tmp_path):
    store = Store(tmp_path)
    store.salvar_dispositivos({
        SALA: dispositivo_base(id=SALA, nome='Sala', canais=[
            {'dp': '1', 'codigo': 'switch_1', 'nome': '', 'tipo': 'luz'},
            {'dp': '2', 'codigo': 'switch_2', 'nome': '', 'tipo': 'tomada'}]),
        QUARTO: dispositivo_base(id=QUARTO, nome='Quarto', ip='10.0.0.51', canais=[
            {'dp': '1', 'codigo': 'switch_1', 'nome': '', 'tipo': 'luz'},
            {'dp': '2', 'codigo': 'switch_2', 'nome': '', 'tipo': 'led'}]),
    })
    falsos = {SALA: DispositivoFalso({'1': False, '2': False}), QUARTO: DispositivoFalso({'1': False, '2': False})}
    controle = Controle(store, fabrica=lambda dev: falsos[dev['id']])
    app = create_app(config=Config(pasta_dados=str(tmp_path)), controle=controle, iniciar_threads=False)
    return app.test_client(), store, falsos


def test_atalho_regras_resolvem_os_botoes(casa):
    cliente, _, _ = casa

    def previa(**regra):
        return cliente.post('/api/atalhos/previa', json=regra).get_json()['alvos']

    assert previa(modo='regra') == [f'{SALA}|1', f'{SALA}|2', f'{QUARTO}|1', f'{QUARTO}|2']  # tudo
    assert previa(modo='regra', tipos=['luz']) == [f'{SALA}|1', f'{QUARTO}|1']               # todas as luzes
    assert previa(modo='regra', exceto=[f'{SALA}|2']) == [f'{SALA}|1', f'{QUARTO}|1', f'{QUARTO}|2']  # tudo exceto
    assert previa(modo='regra', dispositivos=[QUARTO]) == [f'{QUARTO}|1', f'{QUARTO}|2']    # um cômodo
    assert previa(modo='regra', tipos=['luz', 'led'], dispositivos=[QUARTO]) == [f'{QUARTO}|1', f'{QUARTO}|2']
    assert previa(modo='selecao', botoes=[f'{QUARTO}|2', f'{SALA}|1']) == [f'{SALA}|1', f'{QUARTO}|2']
    assert previa(modo='regra', tipos=['ventilador']) == []


def test_atalho_crud_e_validacao(casa):
    cliente, store, _ = casa
    assert cliente.post('/api/atalhos', json={'nome': '', 'acao': 'ligar'}).status_code == 400
    assert cliente.post('/api/atalhos', json={'nome': 'X', 'acao': 'explodir'}).status_code == 400
    assert cliente.post('/api/atalhos', json={'nome': 'X', 'acao': 'ligar', 'tipos': ['foguete']}).status_code == 400
    assert cliente.post('/api/atalhos', json={'nome': 'X', 'acao': 'ligar', 'tipos': ['ventilador']}).status_code == 400
    assert cliente.post('/api/atalhos', json={'nome': 'X', 'acao': 'ligar', 'modo': 'selecao'}).status_code == 400
    r = cliente.post('/api/atalhos', json={'nome': 'Luzes', 'icone': '💡', 'acao': 'alternar', 'tipos': ['luz']})
    assert r.status_code == 201
    a = r.get_json()
    assert a['alvos'] == [f'{SALA}|1', f'{QUARTO}|1']
    assert cliente.put(f"/api/atalhos/{a['id']}", json={'acao': 'desligar'}).get_json()['acao'] == 'desligar'
    assert [x['nome'] for x in cliente.get('/api/atalhos').get_json()['atalhos']] == ['Luzes']
    assert cliente.delete(f"/api/atalhos/{a['id']}").status_code == 204
    assert store.atalhos() == []


def test_atalho_executa_ligar_e_desligar(casa):
    cliente, _, falsos = casa
    a = cliente.post('/api/atalhos', json={'nome': 'Tudo menos a tomada', 'acao': 'ligar',
                                           'exceto': [f'{SALA}|2']}).get_json()
    r = cliente.post(f"/api/atalhos/{a['id']}/executar").get_json()
    assert r == {'acao': 'ligar', 'alvos': 3, 'ok': 3, 'falhas': []}
    assert falsos[SALA].estados == {'1': True, '2': False}
    assert falsos[QUARTO].estados == {'1': True, '2': True}
    # o painel já mostra o estado novo, sem esperar a próxima leitura
    estados = {d['id']: d['estado']['canais'] for d in cliente.get('/api/dispositivos').get_json()['dispositivos']}
    assert estados[QUARTO] == {'1': True, '2': True}


def test_atalho_alternar_desliga_se_algum_ligado(casa):
    cliente, _, falsos = casa
    a = cliente.post('/api/atalhos', json={'nome': 'Luzes', 'acao': 'alternar', 'tipos': ['luz']}).get_json()
    assert cliente.post(f"/api/atalhos/{a['id']}/executar").get_json()['acao'] == 'ligar'   # tudo apagado: liga
    assert falsos[SALA].estados['1'] is True and falsos[QUARTO].estados['1'] is True
    falsos[SALA].estados['1'] = False
    cliente.post('/api/atualizar')  # uma luz apagou na parede; a outra segue acesa
    assert cliente.post(f"/api/atalhos/{a['id']}/executar").get_json()['acao'] == 'desligar'
    assert falsos[QUARTO].estados['1'] is False


def test_atalho_com_dispositivo_fora_do_ar(casa):
    cliente, _, falsos = casa
    falsos[QUARTO].online = False
    a = cliente.post('/api/atalhos', json={'nome': 'Tudo', 'acao': 'ligar'}).get_json()
    r = cliente.post(f"/api/atalhos/{a['id']}/executar").get_json()
    assert r['ok'] == 2 and len(r['falhas']) == 2   # os 2 da sala foram; os 2 do quarto falharam
    assert {f['botao'] for f in r['falhas']} == {f'{QUARTO}|1', f'{QUARTO}|2'}
    assert falsos[SALA].estados == {'1': True, '2': True}


def test_atalho_pega_dispositivo_novo(casa):
    cliente, store, _ = casa
    a = cliente.post('/api/atalhos', json={'nome': 'Luzes', 'acao': 'ligar', 'tipos': ['luz']}).get_json()
    devs = store.dispositivos()
    devs['eb000000000000000novo1'] = dispositivo_base(id='eb000000000000000novo1', nome='Novo', canais=[
        {'dp': '1', 'codigo': 'switch_1', 'nome': '', 'tipo': 'luz'}])
    store.salvar_dispositivos(devs)
    alvos = cliente.get('/api/atalhos').get_json()['atalhos'][0]['alvos']
    assert 'eb000000000000000novo1|1' in alvos and a['id']


# ---------- tomada com medição, IP manual e versão ----------

class TomadaFalsa(DispositivoFalso):
    """Só responde na versão certa; registra qualquer comando recebido."""
    def __init__(self, versao_certa='3.5', **kw):
        super().__init__({'1': True, '18': 2539, '19': 2596, '20': 1160}, **kw)
        self.versao_certa = versao_certa
        self.versao = None
        self.comandos = []

    def status(self):
        if self.versao != self.versao_certa:
            return {'Error': 'Check device key or version', 'Err': '914'}
        return super().status()

    def set_value(self, dp, valor):
        self.comandos.append((dp, valor))
        return super().set_value(dp, valor)


def tomada_base(**extra):
    d = dispositivo_base(id='eb0000000000000tomada1', nome='Tomada', categoria='cz', ip='', versao='',
                         canais=[{'dp': '1', 'codigo': 'switch_1', 'nome': '', 'tipo': 'tomada'}],
                         medidas={'potencia': {'dp': '19', 'escala': 1, 'unidade': 'W'},
                                  'corrente': {'dp': '18', 'escala': 0, 'unidade': 'mA'},
                                  'tensao': {'dp': '20', 'escala': 1, 'unidade': 'V'}})
    d.update(extra)
    return d


def test_descobre_versao_so_com_leitura(tmp_path):
    store = Store(tmp_path)
    store.salvar_dispositivos({'eb0000000000000tomada1': tomada_base(ip_manual='10.0.0.31')})
    falsa = TomadaFalsa('3.5')

    def fabrica(dev):
        falsa.versao = dev['versao']
        return falsa
    ctl = Controle(store, fabrica=fabrica)
    e = ctl.estado('eb0000000000000tomada1')
    assert e['online'] and e['canais'] == {'1': True}
    assert falsa.comandos == []                                   # nenhum comando para descobrir a versão
    assert store.dispositivo('eb0000000000000tomada1')['versao'] == '3.5'
    assert e['medidas'] == {'potencia': {'valor': 259.6, 'unidade': 'W'},
                            'corrente': {'valor': 2.539, 'unidade': 'A'},
                            'tensao': {'valor': 116.0, 'unidade': 'V'}}


def test_sem_ip_pede_ip_manual(tmp_path):
    store = Store(tmp_path)
    store.salvar_dispositivos({'eb0000000000000tomada1': tomada_base()})
    e = Controle(store, fabrica=lambda dev: pytest.fail('não deveria conectar')).estado('eb0000000000000tomada1')
    assert e['online'] is False and 'IP' in e['erro']


def test_patch_ip_manual(tmp_path):
    store = Store(tmp_path)
    store.salvar_dispositivos({'eb0000000000000tomada1': tomada_base()})
    app = create_app(config=Config(pasta_dados=str(tmp_path)),
                     controle=Controle(store, fabrica=lambda dev: TomadaFalsa('')), iniciar_threads=False)
    c = app.test_client()
    assert c.patch('/api/dispositivos/eb0000000000000tomada1', json={'ip_manual': '999.1.1.1'}).status_code == 400
    r = c.patch('/api/dispositivos/eb0000000000000tomada1', json={'ip_manual': '10.0.0.31'}).get_json()
    assert r['ip'] == '10.0.0.31' and r['ip_manual'] == '10.0.0.31' and r['tem_medicao'] is True
    # a descoberta não sobrescreve o IP manual
    store.atualizar_rede('eb0000000000000tomada1', '10.0.0.99', '3.5')
    assert c.get('/api/dispositivos?estado=0').get_json()['dispositivos'][0]['ip'] == '10.0.0.31'
    assert c.patch('/api/dispositivos/eb0000000000000tomada1', json={'ip_manual': ''}).get_json()['ip'] == '10.0.0.99'


def test_consumo_estimado(tmp_path):
    store = Store(tmp_path)
    store.salvar_dispositivos({'eb0000000000000tomada1': tomada_base(ip_manual='10.0.0.31', versao='3.5')})
    falsa = TomadaFalsa('3.5')
    falsa.versao = '3.5'
    t = [datetime(2026, 11, 30, 21, 0, 0)]
    mon = Monitor(store, Controle(store, fabrica=lambda dev: falsa), relogio=lambda: t[0])
    mon.ler()
    for _ in range(12):                 # 12 leituras a cada 5 s, com ~259,6 W
        t[0] += timedelta(seconds=5)
        e = mon.ler(atualizar=False)['eb0000000000000tomada1']
    assert e['energia_hoje_kwh'] == round(259.6 * 60 / 3600 / 1000, 3)   # 1 minuto a 259,6 W
    assert store.consumo()['eb0000000000000tomada1']['2026-11-30'] > 0


def test_tarifa_e_consumo_por_dia(tmp_path):
    store = Store(tmp_path)
    store.salvar_dispositivos({'eb0000000000000tomada1': tomada_base(ip_manual='10.0.0.31', versao='3.5')})
    store.salvar_consumo({'eb0000000000000tomada1': {'2026-11-28': 4000.0, '2026-11-29': 6000.0, '2026-11-30': 1500.0}})
    app = create_app(config=Config(pasta_dados=str(tmp_path)),
                     controle=Controle(store, fabrica=lambda dev: TomadaFalsa('3.5')), iniciar_threads=False)
    app.config['MONITOR'].relogio = lambda: datetime(2026, 11, 30, 21, 0, 0)
    c = app.test_client()
    assert c.get('/api/config').get_json() == {'tarifa_kwh': 0}
    assert c.put('/api/config', json={'tarifa_kwh': 'abc'}).status_code == 400
    assert c.put('/api/config', json={'tarifa_kwh': -1}).status_code == 400
    assert c.put('/api/config', json={'tarifa_kwh': '0,95'}).get_json() == {'tarifa_kwh': 0.95}
    assert store.config()['tarifa_kwh'] == 0.95                    # fica salvo
    r = c.get('/api/consumo/eb0000000000000tomada1?dias=7').get_json()
    assert [(d['dia'], d['kwh'], d['custo'], d['parcial']) for d in r['dias']] == [
        ('2026-11-28', 4.0, 3.8, False), ('2026-11-29', 6.0, 5.7, False), ('2026-11-30', 1.5, 1.42, True)]
    assert r['total_kwh'] == 11.5 and r['total_custo'] == 10.92
    assert r['media_kwh'] == 5.0 and r['media_so_parcial'] is False   # média só dos dias inteiros
    assert r['projecao_30_kwh'] == 150.0 and r['projecao_30_custo'] == 142.5
    assert c.get('/api/consumo/naoexiste').status_code == 404


def test_pagina_do_tablet(ambiente):
    cliente, _, _ = ambiente
    r = cliente.get('/tablet')
    assert r.status_code == 200 and b'tablet.js' in r.data
    m = cliente.get('/tablet.webmanifest')
    assert m.mimetype == 'application/manifest+json'
    assert m.get_json()['start_url'] == '/tablet' and m.get_json()['display'] == 'fullscreen'
