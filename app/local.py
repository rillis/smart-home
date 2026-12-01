"""Controle pela rede local (protocolo Tuya 3.x, porta 6668 do dispositivo).

Cada dispositivo tem uma conexão persistente: abre uma vez, recebe as mudanças de estado
que o próprio dispositivo envia (inclusive de quem aperta o botão na parede) e manda um
heartbeat periódico. Abrir uma conexão nova a cada leitura obrigava o dispositivo a
negociar uma chave de sessão toda vez, e os chips mais simples caíam do Wi-Fi com isso.
"""
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import tinytuya

log = logging.getLogger(__name__)


VERSOES = ('3.5', '3.4', '3.3')   # testadas em ordem quando o aparelho não informa a versão
ERROS_DE_VERSAO = {'904', '914'}  # resposta ilegível / chave ou versão errada: tentar a próxima versão


def ip_efetivo(dev):
    """IP definido à mão (aparelhos que não mandam broadcast) ou o descoberto na rede."""
    return (dev.get('ip_manual') or dev.get('ip') or '').strip()


def medir(dev, dps):
    """Converte os DPs de medição (potência, corrente, tensão) para valores com unidade."""
    saida = {}
    for nome, m in (dev.get('medidas') or {}).items():
        bruto = dps.get(m['dp'])
        if isinstance(bruto, (int, float)):
            valor = bruto / (10 ** m.get('escala', 0))
            if m.get('unidade') == 'mA':
                valor, unidade = valor / 1000, 'A'
            else:
                unidade = m.get('unidade', '')
            saida[nome] = {'valor': round(valor, 3), 'unidade': unidade}
    return saida


class ErroDispositivo(Exception):
    pass


class CanalInexistente(ErroDispositivo):
    pass


class Conexao(threading.Thread):
    HEARTBEAT = 15         # segundos entre heartbeats (mantém o socket aberto)
    CONSULTA = 60          # segundos entre consultas de estado pela conexão aberta
    ESPERAS = (5, 10, 20, 40, 60)  # espera antes de reconectar, crescendo a cada falha seguida
    TIMEOUT_ESCUTA = 1     # segundos que o receive() espera por mensagem
    TIMEOUT_COMANDO = 4    # segundos para respostas de status e comandos

    def __init__(self, dev, fabrica, ao_descobrir_versao=None):
        super().__init__(daemon=True, name=f'conexao-{dev["id"][-6:]}')
        self.dev = dict(dev)
        self._fabrica = fabrica
        self._ao_descobrir_versao = ao_descobrir_versao
        self._lock = threading.RLock()
        self._parar = threading.Event()
        self._d = None
        self.dps = {}
        self.online = False
        self.erro = 'conectando'
        self.lido = False           # já houve alguma tentativa concluída (ok ou falha)
        self._falhas = 0
        self._proxima_tentativa = 0.0
        self._ultimo_hb = 0.0
        self._ultima_consulta = 0.0
        self.conexoes_abertas = 0   # quantas vezes abriu o socket (para diagnóstico)

    def config(self):
        return (ip_efetivo(self.dev), self.dev.get('chave'), str(self.dev.get('versao') or ''))

    # ---- estado ----

    def _tratar(self, r):
        """Interpreta uma resposta do dispositivo. Devolve True (estado), False (falha) ou None."""
        if isinstance(r, dict) and isinstance(r.get('dps'), dict):
            self.dps.update({str(k): v for k, v in r['dps'].items()})
            self.online = True
            self.erro = None
            self.lido = True
            self._falhas = 0
            return True
        if isinstance(r, dict) and (r.get('Err') or r.get('Error')):
            self._falhar(r.get('Error') or f'erro {r.get("Err")}')
            return False
        return None  # timeout sem mensagem ou ack vazio

    def _falhar(self, erro):
        self.online = False
        self.erro = erro or 'sem resposta'
        self.lido = True
        self._fechar()
        self._falhas += 1
        espera = self.ESPERAS[min(self._falhas - 1, len(self.ESPERAS) - 1)]
        self._proxima_tentativa = time.monotonic() + espera

    def _fechar(self):
        if self._d is not None:
            try:
                self._d.close()
            except Exception:
                pass
        self._d = None

    def snapshot(self):
        with self._lock:
            canais = {c['dp']: self.dps.get(c['dp']) for c in self.dev.get('canais', [])}
            return {'online': self.online, 'erro': None if self.online else self.erro,
                    'canais': canais, 'medidas': medir(self.dev, self.dps) if self.online else {},
                    'lido': self.lido}

    # ---- operações (sempre sob a trava: o objeto do tinytuya não é thread-safe) ----

    def _timeout(self, s):
        try:
            self._d.set_socketTimeout(s)
        except Exception:
            pass

    def _abrir(self):
        versao = str(self.dev.get('versao') or '')
        tentativas = [versao] if versao else list(VERSOES)
        for v in tentativas:
            # só status(): descobrir a versão nunca manda comando ao aparelho
            self._d = self._fabrica(dict(self.dev, versao=v))
            self.conexoes_abertas += 1
            self._timeout(self.TIMEOUT_COMANDO)
            agora = time.monotonic()
            self._ultimo_hb = agora
            self._ultima_consulta = agora
            r = self._d.status()
            versao_errada = isinstance(r, dict) and str(r.get('Err')) in ERROS_DE_VERSAO and not versao
            if versao_errada and v != tentativas[-1]:
                self._fechar()
                continue
            if self._tratar(r) and not versao:
                self.dev['versao'] = v
                if self._ao_descobrir_versao:
                    self._ao_descobrir_versao(self.dev['id'], v)
            return

    def _garantir(self, forcar=False):
        """Abre a conexão se estiver fechada. Respeita a espera entre tentativas, salvo se forcar."""
        if self._d is not None:
            return True
        if not forcar and time.monotonic() < self._proxima_tentativa:
            return False
        try:
            self._abrir()
        except Exception as e:
            self._falhar(str(e) or e.__class__.__name__)
        return self._d is not None

    def consultar(self, forcar=False):
        """Pede o estado pela conexão aberta (abre se precisar) e devolve o snapshot."""
        with self._lock:
            if self._d is None:
                self._garantir(forcar=forcar)
            elif self._d is not None:
                try:
                    self._timeout(self.TIMEOUT_COMANDO)
                    self._ultima_consulta = time.monotonic()
                    self._tratar(self._d.status())
                except Exception as e:
                    self._falhar(str(e) or e.__class__.__name__)
            return self.snapshot()

    def comando(self, dp, valor):
        with self._lock:
            if not self._garantir(forcar=True):
                raise ErroDispositivo(self.erro or 'fora do ar')
            try:
                self._timeout(self.TIMEOUT_COMANDO)
                r = self._d.set_value(int(dp), valor)
            except Exception as e:
                self._falhar(str(e) or e.__class__.__name__)
                raise ErroDispositivo(self.erro) from e
            if self._tratar(r) is False:
                raise ErroDispositivo(self.erro)
            if not (isinstance(r, dict) and str(dp) in (r.get('dps') or {})):
                # alguns dispositivos só confirmam com um ack; a mudança real chega depois pela escuta
                self.dps[str(dp)] = valor
                self.online = True
                self.erro = None
            return self.snapshot()

    def ciclo(self):
        """Uma volta do laço: reconecta, escuta mensagens, manda heartbeat e consulta periódica."""
        with self._lock:
            if self._d is None:
                if not self._garantir():
                    return 'esperando'
                return 'conectou' if self._d is not None else 'falhou'
            try:
                self._timeout(self.TIMEOUT_ESCUTA)
                self._tratar(self._d.receive())
                if self._d is None:
                    return 'caiu'
                agora = time.monotonic()
                if agora - self._ultima_consulta >= self.CONSULTA:
                    self._ultima_consulta = agora
                    self._timeout(self.TIMEOUT_COMANDO)
                    self._tratar(self._d.status())
                elif agora - self._ultimo_hb >= self.HEARTBEAT:
                    self._ultimo_hb = agora
                    self._d.heartbeat(nowait=True)
            except Exception as e:
                self._falhar(str(e) or e.__class__.__name__)
                return 'caiu'
            return 'ok'

    def run(self):
        while not self._parar.is_set():
            if self.ciclo() == 'esperando':
                self._parar.wait(1)
            else:
                # dá chance a comandos de outras threads pegarem a trava
                time.sleep(0.01)
        with self._lock:
            self._fechar()

    def parar(self):
        self._parar.set()


class Controle:
    """Gerencia uma conexão por dispositivo, criando, refazendo e encerrando conforme o store."""

    def __init__(self, store, timeout=4, fabrica=None):
        self.store = store
        self.timeout = timeout
        self._fabrica = fabrica or self._criar
        self._conexoes = {}
        self._lock = threading.Lock()
        self._em_threads = False

    def _criar(self, dev):
        d = tinytuya.Device(dev['id'], ip_efetivo(dev), dev['chave'], version=float(dev.get('versao') or 3.4),
                            persist=True, connection_timeout=self.timeout, connection_retry_limit=1,
                            connection_retry_delay=1)
        d.set_socketPersistent(True)
        return d

    @staticmethod
    def _valido(dev):
        if not ip_efetivo(dev):
            return 'IP ainda não descoberto na rede; defina o IP no lápis do dispositivo'
        if not dev.get('chave'):
            return 'sem chave local; sincronize com a nuvem'
        return None

    def _conexao(self, dev_id):
        """Conexão do dispositivo, criada ou refeita se a configuração mudou. None se inválido."""
        dev = self.store.dispositivo(dev_id)
        if dev is None:
            raise KeyError(dev_id)
        if self._valido(dev):
            return None
        with self._lock:
            c = self._conexoes.get(dev_id)
            atual = (ip_efetivo(dev), dev.get('chave'), str(dev.get('versao') or ''))
            if c is not None and c.config() != atual and not (c.config()[:2] == atual[:2] and not atual[2]):
                c.parar()
                c = None
            if c is None:
                c = Conexao(dev, self._fabrica, ao_descobrir_versao=self._guardar_versao)
                self._conexoes[dev_id] = c
                if self._em_threads:
                    c.start()
            else:
                # nomes, tipos e medições podem mudar sem refazer a conexão
                c.dev['canais'] = dev.get('canais', [])
                c.dev['medidas'] = dev.get('medidas', {})
            return c

    def _guardar_versao(self, dev_id, versao):
        log.warning('conexão: %s usa o protocolo %s', dev_id, versao)

        def aplicar(dev):
            dev['versao'] = versao
        self.store.alterar_dispositivo(dev_id, aplicar)

    def sincronizar(self):
        """Cria conexões para dispositivos novos e encerra as de dispositivos removidos."""
        devs = self.store.dispositivos()
        for dev_id in devs:
            try:
                self._conexao(dev_id)
            except KeyError:
                pass
        with self._lock:
            for dev_id in [i for i in self._conexoes if i not in devs]:
                self._conexoes.pop(dev_id).parar()

    def iniciar(self):
        self._em_threads = True
        self.sincronizar()
        with self._lock:
            for c in self._conexoes.values():
                if not c.is_alive():
                    c.start()

    def parar(self):
        with self._lock:
            for c in self._conexoes.values():
                c.parar()

    # ---- leitura ----

    def estado(self, dev_id, atualizar=False):
        dev = self.store.dispositivo(dev_id)
        if dev is None:
            raise KeyError(dev_id)
        invalido = self._valido(dev)
        if invalido:
            return {'online': False, 'erro': invalido, 'canais': {}}
        c = self._conexao(dev_id)
        snap = c.snapshot()
        if atualizar or not snap['lido']:
            snap = c.consultar(forcar=atualizar)
        return {k: snap[k] for k in ('online', 'erro', 'canais', 'medidas')}

    def estados(self, ids, atualizar=False):
        ids = list(ids)

        def um(i):
            try:
                return i, self.estado(i, atualizar=atualizar)
            except KeyError:
                return i, None

        if atualizar and len(ids) > 1:
            # cada dispositivo tem a sua trava: consultas forçadas podem ir em paralelo
            with ThreadPoolExecutor(max_workers=min(8, len(ids))) as ex:
                pares = list(ex.map(um, ids))
        else:
            pares = [um(i) for i in ids]
        return {i: e for i, e in pares if e is not None}

    def diagnostico(self):
        with self._lock:
            return {i: {'conexoes_abertas': c.conexoes_abertas, 'online': c.online, 'falhas_seguidas': c._falhas}
                    for i, c in self._conexoes.items()}

    # ---- comando ----

    def definir(self, dev_id, dp, ligado):
        dev = self.store.dispositivo(dev_id)
        if dev is None:
            raise KeyError(dev_id)
        if dp not in {c['dp'] for c in dev.get('canais', [])}:
            raise CanalInexistente(f'o dispositivo não tem o botão {dp}')
        invalido = self._valido(dev)
        if invalido:
            raise ErroDispositivo(invalido)
        snap = self._conexao(dev_id).comando(dp, bool(ligado))
        return {k: snap[k] for k in ('online', 'erro', 'canais', 'medidas')}
