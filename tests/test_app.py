from datetime import datetime

import pytest

from app.automacao import Automacao, regras_do_minuto
from app.config import Config
from app.local import Controle
from app.monitor import FALHAS_OFFLINE, Monitor
from app.nuvem import sincronizar
from app.store import Store
from app.web import create_app

DEV_ID = 'eb0000000000000000abcd'


class DispositivoFalso:
    def __init__(self, estados, online=True):
        self.estados = estados
        self.online = online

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
    mon = Monitor(store, Controle(store, fabrica=lambda dev: falso))
    assert mon.ler()[DEV_ID]['status'] == 'online'

    falso.online = False
    e = mon.ler()[DEV_ID]
    assert e['status'] == 'instavel' and e['canais'] == {'1': True, '2': False}  # mantém o último estado
    for _ in range(FALHAS_OFFLINE - 1):
        e = mon.ler()[DEV_ID]
    assert e['status'] == 'offline' and e['fora_desde']
    ev = store.historico()
    assert len(ev) == 1 and ev[0]['fim'] is None and 'Unreachable' in ev[0]['erro']

    falso.online = True
    assert mon.ler()[DEV_ID]['status'] == 'online'
    ev = store.historico()
    assert ev[0]['fim'] and ev[0]['segundos'] >= 0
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
