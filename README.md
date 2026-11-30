# smart-home

Controle da casa pela rede local: um painel web e uma API HTTP para ligar e desligar interruptores, tomadas e lâmpadas Tuya / Smart Life, com regras por horário.

Os comandos vão direto do servidor para o dispositivo, pela rede local. A nuvem da Tuya só é usada para buscar a lista de dispositivos e as chaves locais.

## Como funciona

O painel tem duas abas:

- **Dispositivos**: um cartão por dispositivo, com um botão de liga e desliga para cada canal (por exemplo, os dois botões de um interruptor duplo) e o estado atual, que se atualiza sozinho. O lápis renomeia o dispositivo e os botões e define o **tipo** de cada botão (luz, LED, tomada, ventilador ou outro), só no painel, sem mexer no app. O nome do botão é opcional: sem ele, o botão aparece com o nome do tipo.
- **Rotinas**: rotinas por horário, criadas e editadas num modal. Cada uma pode ser pausada ou executada na hora, e mostra o resultado da última execução.

Por trás:

- **Sincronizar nuvem**: busca na plataforma de desenvolvedor da Tuya os dispositivos da conta Smart Life ligada ao projeto, a chave local de cada um e quais funções são botões (`switch_1`, `switch_2`, `switch_led`...). Guarda tudo em `data/dispositivos.json`.
- **Descoberta**: os dispositivos Tuya mandam broadcasts UDP na rede local a cada poucos segundos. O serviço escuta esses broadcasts para descobrir o IP e a versão do protocolo de cada um, sem precisar configurar nada.
- **Leitura central**: a cada 20 segundos o serviço lê todos os dispositivos e guarda o último estado. O painel e a API mostram esse resultado, então o número de conexões com os dispositivos não depende de quantas abas estão abertas. O botão **↻ Atualizar** lê todos na hora.
- **Status**: `online`; `instavel` quando o dispositivo deixou de responder há pouco (até 3 leituras seguidas), mostrando o último estado conhecido; e `offline` depois disso.
- **Quedas**: cada vez que um dispositivo online para de responder, o serviço registra a hora em que caiu e quanto tempo levou para voltar, em `data/historico.json`. A tag de status do cartão (online, instável ou offline) mostra quantas vezes ele caiu no dia, e um clique nela abre o histórico num modal. O botão **🗑 Zerar quedas**, no topo, apaga o histórico de todos. Isso ajuda a ver se o problema é de Wi-Fi num cômodo ou num horário.
- **Controle**: liga e desliga cada botão pela rede local.
- **Rotinas**: regras do tipo "ligar o botão X às 18:30, de segunda a sexta", guardadas em `data/regras.json`. Cada regra roda uma vez no minuto marcado.

A chave local muda toda vez que um dispositivo é pareado de novo no app. Depois de parear, rode a sincronização outra vez.

## Configuração

1. Crie um projeto na plataforma de desenvolvedor da Tuya (Cloud → Development), do tipo Smart Home, no mesmo data center da sua conta.
2. No projeto, vá em Devices → Link App Account e leia o QR com o app Smart Life ou Tuya Smart.
3. Copie o `.env.example` para `.env` e preencha com o Access ID e o Access Secret do projeto:

   ```bash
   cp .env.example .env
   ```

| Variável | Para quê |
|---|---|
| `TUYA_ACCESS_ID` | Access ID / Client ID do projeto |
| `TUYA_ACCESS_SECRET` | Access Secret / Client Secret do projeto |
| `TUYA_REGION` | Data center: `us` (padrão), `eu`, `cn`, `in`, `sg`... |

A porta do painel fica em `PORTA`, no `docker-compose.yml`.

## Rodar

```bash
docker compose up -d --build
```

O container usa a rede do host (`network_mode: host`) para receber os broadcasts dos dispositivos.

Depois de subir, abra o painel e clique em **Sincronizar nuvem**. Os dispositivos aparecem assim que o broadcast de cada um chega, em poucos segundos.

Para desenvolver sem Docker:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
set -a; . ./.env; set +a
PORTA=8000 .venv/bin/gunicorn -c gunicorn.conf.py 'app.web:create_app()'
```

## API

Todas as respostas são JSON. O `estado` de cada dispositivo traz `status` (`online`, `instavel` ou `offline`), `canais` (`{dp: true/false}`, o último conhecido quando fora do ar), `lido_em`, `ultimo_ok_em` e `fora_desde`. Cada botão (`canais`) vem com `dp`, `tipo`, `nome_proprio` (o nome definido, vazio se nenhum) e `nome` (o próprio ou, sem ele, o nome do tipo). O tipo padrão é `tomada` para tomadas e `luz` para o resto, e a lista de tipos aceitos vem em `tipos`, no `GET /api/dispositivos`.

| Método | Caminho | O que faz |
|---|---|---|
| `GET` | `/api/dispositivos` | Lista os dispositivos com o último estado lido e o resumo de quedas do dia (`?ao_vivo=1` lê na hora; `?estado=0` não traz estado) |
| `POST` | `/api/atualizar` | Lê todos os dispositivos na hora e devolve a lista |
| `GET` | `/api/dispositivos/<id>` | Um dispositivo com o estado (`?ao_vivo=1` lê na hora) |
| `GET` | `/api/historico` | Quedas registradas, da mais recente para a mais antiga (`?dispositivo=<id>`, `?limite=50`) |
| `DELETE` | `/api/historico` | Apaga o histórico de quedas de todos os dispositivos |
| `PATCH` | `/api/dispositivos/<id>` | Renomeia e define o tipo de cada botão (`"nome": ""` apaga o nome do botão): `{"nome": "Sala", "canais": {"1": {"nome": "Luz", "tipo": "luz"}, "2": {"nome": "LED", "tipo": "led"}}}` |
| `POST` | `/api/dispositivos/<id>/canais/<dp>` | `{"acao": "ligar" \| "desligar" \| "alternar"}` ou `{"ligado": true}` |
| `POST` | `/api/sincronizar` | Busca dispositivos e chaves na nuvem |
| `GET` | `/api/regras` | Lista as regras, com o resultado da última execução |
| `POST` | `/api/regras` | Cria: `{"nome": "Noite", "dispositivo": "<id>", "dp": "2", "acao": "ligar", "hora": "18:30", "dias": [0,1,2,3,4]}` |
| `PUT` | `/api/regras/<id>` | Altera campos (ex.: `{"ativa": false}`) |
| `DELETE` | `/api/regras/<id>` | Apaga |
| `POST` | `/api/regras/<id>/executar` | Executa a regra agora |
| `GET` | `/health` | Verificação de saúde |

`dias`: 0 = segunda ... 6 = domingo. Os horários seguem o fuso do container (`TZ` no `Dockerfile`).

Exemplo:

```bash
curl -X POST http://<servidor>:<porta>/api/dispositivos/eb0000000000000000abcd/canais/1 \
  -H 'Content-Type: application/json' -d '{"acao": "alternar"}'
```

## Testes

```bash
.venv/bin/python -m pytest
```

Os testes usam dispositivos e nuvem falsos. Não acessam a rede.
