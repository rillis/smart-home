"""Regras por horário: liga ou desliga um botão num horário, nos dias escolhidos."""
import logging
import re
import threading
import time
import uuid
from datetime import datetime, timedelta

log = logging.getLogger(__name__)

HORA = re.compile(r'^([01]\d|2[0-3]):[0-5]\d$')
ACOES = ('ligar', 'desligar')


class RegraInvalida(ValueError):
    pass


def validar(dados, store):
    """Normaliza uma regra vinda da API. Levanta RegraInvalida."""
    hora = str(dados.get('hora', '')).strip()
    if not HORA.match(hora):
        raise RegraInvalida('hora deve ser HH:MM')
    dias = dados.get('dias', list(range(7)))
    if not isinstance(dias, list) or not dias or any(d not in range(7) for d in dias):
        raise RegraInvalida('dias deve ser uma lista de 0 (segunda) a 6 (domingo)')
    acao = dados.get('acao')
    if acao not in ACOES:
        raise RegraInvalida('acao deve ser ligar ou desligar')
    dev = store.dispositivo(str(dados.get('dispositivo', '')))
    if dev is None:
        raise RegraInvalida('dispositivo não encontrado')
    dp = str(dados.get('dp', ''))
    if dp not in {c['dp'] for c in dev.get('canais', [])}:
        raise RegraInvalida('botão não encontrado no dispositivo')
    return {
        'id': dados.get('id') or uuid.uuid4().hex[:8],
        'nome': str(dados.get('nome') or '').strip()[:60],
        'hora': hora,
        'dias': sorted(set(dias)),
        'dispositivo': dev['id'],
        'dp': dp,
        'acao': acao,
        'ativa': bool(dados.get('ativa', True)),
    }


def regras_do_minuto(regras, momento):
    hhmm = momento.strftime('%H:%M')
    dia = momento.weekday()
    return [r for r in regras if r.get('ativa') and r['hora'] == hhmm and dia in r['dias']]


class Automacao(threading.Thread):
    MAX_ATRASO = 5  # minutos que ainda são executados se o processo atrasar

    def __init__(self, store, controle, monitor=None):
        super().__init__(daemon=True, name='automacao')
        self.store = store
        self.controle = controle
        self.monitor = monitor
        self.ultimas = {}  # id da regra -> {'em': iso, 'ok': bool, 'erro': str|None}
        self._parar = threading.Event()

    def executar(self, regra):
        try:
            leitura = self.controle.definir(regra['dispositivo'], regra['dp'], regra['acao'] == 'ligar')
            if self.monitor:
                self.monitor.apos_comando(regra['dispositivo'], leitura)
            res = {'ok': True, 'erro': None}
        except Exception as e:  # dispositivo fora do ar, chave trocada etc.
            res = {'ok': False, 'erro': str(e) or e.__class__.__name__}
        res['em'] = datetime.now().isoformat(timespec='seconds')
        self.ultimas[regra['id']] = res
        log.warning('automação: %s %s -> %s', regra.get('nome') or regra['id'], regra['acao'], res)
        return res

    def processar(self, momento):
        for regra in regras_do_minuto(self.store.regras(), momento):
            self.executar(regra)

    def run(self):
        ultimo = datetime.now().replace(second=0, microsecond=0)
        while not self._parar.is_set():
            agora = datetime.now().replace(second=0, microsecond=0)
            if agora > ultimo:
                inicio = max(ultimo + timedelta(minutes=1), agora - timedelta(minutes=self.MAX_ATRASO - 1))
                m = inicio
                while m <= agora:
                    try:
                        self.processar(m)
                    except Exception:
                        log.exception('automação: erro no minuto %s', m)
                    m += timedelta(minutes=1)
                ultimo = agora
            self._parar.wait(60 - time.localtime().tm_sec + 0.5)

    def parar(self):
        self._parar.set()
