"""Leitura central: lê todos os dispositivos de tempos em tempos e guarda o último estado.

O painel e a API leem desse cache, então o número de conexões com os dispositivos não
depende de quantas abas estão abertas. Também registra as quedas (de online para fora do ar).
"""
import logging
import threading
import time
from datetime import datetime

log = logging.getLogger(__name__)

INTERVALO = 20        # segundos entre leituras
FALHAS_OFFLINE = 3    # leituras seguidas com falha até "offline"; antes disso é "instável"
MAX_EVENTOS = 1000    # eventos guardados no histórico


def _agora():
    return datetime.now().isoformat(timespec='seconds')


class Monitor(threading.Thread):
    def __init__(self, store, controle, intervalo=INTERVALO):
        super().__init__(daemon=True, name='monitor')
        self.store = store
        self.controle = controle
        self.intervalo = intervalo
        self._cache = {}  # id -> estado
        self._lock = threading.RLock()
        self._parar = threading.Event()
        self._acordar = threading.Event()

    # ---- estado ----

    def _registrar(self, dev_id, leitura, agora=None):
        """Junta uma leitura nova ao que já se sabia do dispositivo."""
        agora = agora or _agora()
        with self._lock:
            antes = self._cache.get(dev_id, {})
            if leitura['online']:
                if antes.get('status') in ('instavel', 'offline'):
                    self._fechar_queda(dev_id, agora)
                novo = {
                    'status': 'online', 'online': True, 'canais': leitura['canais'], 'erro': None,
                    'lido_em': agora, 'ultimo_ok_em': agora, 'falhas': 0, 'fora_desde': None,
                }
            else:
                falhas = antes.get('falhas', 0) + 1
                ja_esteve_online = bool(antes.get('ultimo_ok_em'))
                if antes.get('status') == 'online':
                    self._abrir_queda(dev_id, agora, leitura.get('erro'))
                status = 'instavel' if ja_esteve_online and falhas < FALHAS_OFFLINE else 'offline'
                novo = {
                    'status': status, 'online': False,
                    'canais': antes.get('canais', {}),  # último estado conhecido
                    'erro': leitura.get('erro'), 'lido_em': agora,
                    'ultimo_ok_em': antes.get('ultimo_ok_em'), 'falhas': falhas,
                    'fora_desde': antes.get('fora_desde') or agora,
                }
            self._cache[dev_id] = novo
            return dict(novo)

    def estado(self, dev_id):
        with self._lock:
            e = self._cache.get(dev_id)
            return dict(e) if e else None

    def ler(self, ids=None):
        """Lê agora os dispositivos (todos, se ids for None) e devolve {id: estado}."""
        ids = list(self.store.dispositivos()) if ids is None else list(ids)
        leituras = self.controle.estados(ids)
        return {i: self._registrar(i, leituras[i]) for i in ids}

    def estados(self, ids):
        """Estados do cache; lê na hora os que ainda não têm leitura."""
        faltando = [i for i in ids if self.estado(i) is None]
        if faltando:
            self.ler(faltando)
        return {i: self.estado(i) for i in ids}

    def apos_comando(self, dev_id, leitura):
        """Atualiza o cache com o estado devolvido por um comando."""
        with self._lock:
            antes = self._cache.get(dev_id, {})
            canais = dict(antes.get('canais') or {})
            canais.update(leitura.get('canais') or {})
        return self._registrar(dev_id, {'online': True, 'canais': canais, 'erro': None})

    def apos_falha(self, dev_id, erro):
        """Um comando falhou por rede: conta como leitura com falha."""
        return self._registrar(dev_id, {'online': False, 'canais': {}, 'erro': erro})

    def esquecer_removidos(self):
        ids = set(self.store.dispositivos())
        with self._lock:
            for i in list(self._cache):
                if i not in ids:
                    del self._cache[i]

    # ---- histórico de quedas ----

    def _abrir_queda(self, dev_id, agora, erro):
        eventos = self.store.historico()
        eventos.append({'dispositivo': dev_id, 'inicio': agora, 'fim': None, 'erro': erro})
        self.store.salvar_historico(eventos[-MAX_EVENTOS:])
        log.warning('monitor: %s fora do ar (%s)', dev_id, erro)

    def _fechar_queda(self, dev_id, agora):
        eventos = self.store.historico()
        for ev in reversed(eventos):
            if ev['dispositivo'] == dev_id and ev['fim'] is None:
                ev['fim'] = agora
                ev['segundos'] = int((datetime.fromisoformat(agora) - datetime.fromisoformat(ev['inicio'])).total_seconds())
                log.warning('monitor: %s voltou depois de %ss', dev_id, ev['segundos'])
                self.store.salvar_historico(eventos)
                break

    def resumo_quedas(self, dev_id, eventos=None):
        eventos = [e for e in (eventos if eventos is not None else self.store.historico()) if e['dispositivo'] == dev_id]
        hoje = datetime.now().date().isoformat()
        return {
            'hoje': sum(1 for e in eventos if e['inicio'][:10] == hoje),
            'ultima': eventos[-1] if eventos else None,
        }

    # ---- laço ----

    def atualizar_agora(self):
        self._acordar.set()

    def run(self):
        while not self._parar.is_set():
            inicio = time.monotonic()
            try:
                self.esquecer_removidos()
                self.ler()
            except Exception:
                log.exception('monitor: erro na leitura')
            espera = max(1.0, self.intervalo - (time.monotonic() - inicio))
            self._acordar.wait(espera)
            self._acordar.clear()

    def parar(self):
        self._parar.set()
        self._acordar.set()
