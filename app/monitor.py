"""Estado central: junta o que as conexões persistentes sabem de cada dispositivo.

O painel e a API leem desse cache, sem abrir conexão com os dispositivos. O monitor também
classifica o status (online, instável, offline) e registra as quedas (de online para fora do ar).
"""
import logging
import threading
import time
from datetime import datetime

log = logging.getLogger(__name__)

INTERVALO = 5           # segundos entre olhadas no estado das conexões (não usa a rede)
LIMITE_INSTAVEL = 60    # segundos fora do ar ainda mostrados como "instável"; depois, "offline"
MAX_EVENTOS = 1000      # eventos guardados no histórico
LACUNA_MAX = 180        # segundos sem leitura de potência que não entram na soma de energia
GRAVAR_ENERGIA = 60     # segundos entre gravações do consumo em disco


class Monitor(threading.Thread):
    def __init__(self, store, controle, intervalo=INTERVALO, relogio=datetime.now):
        super().__init__(daemon=True, name='monitor')
        self.store = store
        self.controle = controle
        self.intervalo = intervalo
        self.relogio = relogio
        self._cache = {}  # id -> estado
        self._potencia = {}  # id -> (datetime, watts) da última leitura, para estimar energia
        self._consumo = None  # {id: {dia: wh}}, carregado sob demanda
        self._consumo_gravado = None
        self._lock = threading.RLock()
        self._parar = threading.Event()
        self._acordar = threading.Event()

    # ---- estado ----

    def _agora(self):
        return self.relogio().isoformat(timespec='seconds')

    def _registrar(self, dev_id, leitura, agora=None):
        """Junta uma leitura nova ao que já se sabia do dispositivo."""
        agora = agora or self._agora()
        with self._lock:
            antes = self._cache.get(dev_id, {})
            if leitura['online']:
                if antes.get('status') in ('instavel', 'offline'):
                    self._fechar_queda(dev_id, agora)
                medidas = leitura.get('medidas') or antes.get('medidas') or {}
                novo = {
                    'status': 'online', 'online': True, 'canais': leitura['canais'], 'erro': None,
                    'medidas': medidas,
                    'lido_em': agora, 'ultimo_ok_em': agora, 'falhas': 0, 'fora_desde': None,
                }
                if 'potencia' in medidas:
                    novo['energia_hoje_kwh'] = self._somar_energia(dev_id, agora, medidas['potencia']['valor'])
            else:
                falhas = antes.get('falhas', 0) + 1
                ja_esteve_online = bool(antes.get('ultimo_ok_em'))
                if antes.get('status') == 'online':
                    self._abrir_queda(dev_id, agora, leitura.get('erro'))
                fora_desde = antes.get('fora_desde') or agora
                fora_ha = (datetime.fromisoformat(agora) - datetime.fromisoformat(fora_desde)).total_seconds()
                status = 'instavel' if ja_esteve_online and fora_ha < LIMITE_INSTAVEL else 'offline'
                novo = {
                    'status': status, 'online': False,
                    'canais': antes.get('canais', {}),  # último estado conhecido
                    'medidas': {},
                    'erro': leitura.get('erro'), 'lido_em': agora,
                    'ultimo_ok_em': antes.get('ultimo_ok_em'), 'falhas': falhas,
                    'fora_desde': fora_desde,
                }
            self._cache[dev_id] = novo
            return dict(novo)

    # ---- consumo estimado (potência integrada no tempo) ----

    def _somar_energia(self, dev_id, agora_iso, watts):
        """Soma a energia desde a última leitura de potência e devolve o total do dia em kWh."""
        agora = datetime.fromisoformat(agora_iso)
        dia = agora.date().isoformat()
        if self._consumo is None:
            self._consumo = self.store.consumo()
        por_dia = self._consumo.setdefault(dev_id, {})
        anterior = self._potencia.get(dev_id)
        if anterior and anterior[0].date() == agora.date():
            segundos = (agora - anterior[0]).total_seconds()
            if 0 < segundos <= LACUNA_MAX:
                por_dia[dia] = por_dia.get(dia, 0.0) + (anterior[1] + watts) / 2 * segundos / 3600
        self._potencia[dev_id] = (agora, watts)
        por_dia.setdefault(dia, 0.0)
        if self._consumo_gravado is None or (agora - self._consumo_gravado).total_seconds() >= GRAVAR_ENERGIA:
            # guarda só os últimos 90 dias de cada aparelho
            for i in self._consumo:
                for d in sorted(self._consumo[i])[:-90]:
                    del self._consumo[i][d]
            self.store.salvar_consumo(self._consumo)
            self._consumo_gravado = agora
        return round(por_dia[dia] / 1000, 3)

    def gravar_consumo(self):
        """Grava o consumo acumulado em memória (chamado também ao encerrar o serviço)."""
        with self._lock:
            if self._consumo is not None:
                self.store.salvar_consumo(self._consumo)

    def consumo_por_dia(self, dev_id):
        """{dia: wh} do aparelho, incluindo o que ainda não foi gravado em disco."""
        with self._lock:
            fonte = self._consumo if self._consumo is not None else self.store.consumo()
            return dict(fonte.get(dev_id, {}))

    def estado(self, dev_id):
        with self._lock:
            e = self._cache.get(dev_id)
            return dict(e) if e else None

    def ler(self, ids=None, atualizar=True):
        """Atualiza o cache (todos, se ids for None) e devolve {id: estado}.

        atualizar=True pede o estado ao dispositivo pela conexão aberta; False só copia o que
        a conexão já sabe (sem rede).
        """
        ids = list(self.store.dispositivos()) if ids is None else list(ids)
        leituras = self.controle.estados(ids, atualizar=atualizar)
        return {i: self._registrar(i, leituras[i]) for i in ids if i in leituras}

    def estados(self, ids):
        """Estados do cache; preenche na hora os que ainda não têm leitura."""
        faltando = [i for i in ids if self.estado(i) is None]
        if faltando:
            self.ler(faltando, atualizar=False)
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
        hoje = self.relogio().date().isoformat()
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
                self.controle.sincronizar()
                self.ler(atualizar=False)
            except Exception:
                log.exception('monitor: erro na leitura')
            espera = max(1.0, self.intervalo - (time.monotonic() - inicio))
            self._acordar.wait(espera)
            self._acordar.clear()

    def parar(self):
        self._parar.set()
        self._acordar.set()
