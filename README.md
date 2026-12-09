# smart-home

Controle da casa pela rede local: um painel web e uma API HTTP para ligar e desligar interruptores, tomadas e lâmpadas Tuya / Smart Life, com regras por horário.

Os comandos vão direto do servidor para o dispositivo, pela rede local. A nuvem da Tuya só é usada para buscar a lista de dispositivos e as chaves locais.

## Como funciona

O painel tem duas abas:

- **Dispositivos**: um cartão por dispositivo, com um botão de liga e desliga para cada canal (por exemplo, os dois botões de um interruptor duplo) e o estado atual, que se atualiza sozinho. O lápis renomeia o dispositivo e os botões e define o **tipo** de cada botão (luz, LED, tomada, ventilador ou outro), só no painel, sem mexer no app. O nome do botão é opcional: sem ele, o botão aparece com o nome do tipo.
- **Rotinas**: rotinas por horário, criadas e editadas num modal. Cada uma pode ser pausada ou executada na hora, e mostra o resultado da última execução.

No topo da aba Dispositivos ficam os **atalhos**: botões que ligam, desligam ou alternam um grupo de botões de uma vez. O grupo pode ser:

- **Por regra**: todos os botões, filtrados por tipo (ex.: só as luzes) e/ou por cômodo, menos os que você desmarcar ("tudo exceto"). A regra é aplicada na hora de executar, então dispositivos novos entram sozinhos.
- **Um por um**: só os botões escolhidos.

**Alternar** desliga todos se algum estiver ligado; se estiver tudo desligado, liga todos.

Desligar um botão do tipo **tomada** sempre pede confirmação: na chave do cartão, num atalho que vai desligá-la, ao salvar uma rotina que a desliga e ao testar essa rotina.

Tomadas com leitura de consumo mostram no cartão a potência, a corrente e a tensão, e uma estimativa do consumo do dia em kWh, calculada a partir da potência lida. Clicando nessa linha, abre o **consumo por dia**: um gráfico de barras dos últimos 7, 30 ou 90 dias (o dia de hoje aparece mais claro, porque ainda está em andamento), o total e o custo do período, a média por dia e uma projeção de 30 dias. A **tarifa** (R$ por kWh) é definida ali mesmo e fica salva em `data/config.json`, valendo para todas as tomadas.

Por trás:

- **Sincronizar nuvem**: busca na plataforma de desenvolvedor da Tuya os dispositivos da conta Smart Life ligada ao projeto, a chave local de cada um e quais funções são botões (`switch_1`, `switch_2`, `switch_led`...). Guarda tudo em `data/dispositivos.json`.
- **Descoberta**: os dispositivos Tuya mandam broadcasts UDP na rede local a cada poucos segundos. O serviço escuta esses broadcasts para descobrir o IP e a versão do protocolo de cada um, sem precisar configurar nada. Alguns aparelhos não mandam broadcast: para esses, defina o **IP fixo** no lápis do dispositivo. Se a versão do protocolo não for conhecida, o serviço descobre testando as versões 3.5, 3.4 e 3.3 só com leitura de estado.
- **Medições**: na sincronização, o serviço guarda quais DPs de cada aparelho são de potência, corrente e tensão (`cur_power`, `cur_current`, `cur_voltage`). O consumo estimado de cada dia fica em `data/consumo.json` (últimos 90 dias).
- **Conexão persistente**: o serviço mantém uma conexão aberta com cada dispositivo, com heartbeat a cada 15 s e uma consulta de estado por minuto. As mudanças feitas no botão da parede chegam na hora. Abrir uma conexão nova a cada leitura obriga o dispositivo a negociar uma chave de sessão toda vez, e os mais simples chegam a cair do Wi-Fi com isso. Se a conexão cai, a reconexão espera 5, 10, 20, 40 e depois 60 s entre as tentativas. O painel e a API leem o estado guardado, sem abrir conexão; o botão **↻ Atualizar** pede o estado de todos na hora.
- **Status**: `online`; `instavel` quando o dispositivo deixou de responder há menos de 1 minuto, mostrando o último estado conhecido; e `offline` depois disso.
- **Quedas**: cada vez que um dispositivo online para de responder, o serviço registra a hora em que caiu e quanto tempo levou para voltar, em `data/historico.json`. A tag de status do cartão (online, instável ou offline) mostra quantas vezes ele caiu no dia, e um clique nela abre o histórico num modal. O botão **🗑 Zerar quedas**, no topo, apaga o histórico de todos. Isso ajuda a ver se o problema é de Wi-Fi num cômodo ou num horário.
- **Controle**: liga e desliga cada botão pela rede local.
- **Rotinas**: regras do tipo "ligar o botão X às 18:30, de segunda a sexta", guardadas em `data/regras.json`. Cada regra roda uma vez no minuto marcado.

A chave local muda toda vez que um dispositivo é pareado de novo no app. Depois de parear, rode a sincronização outra vez.

## Tablet

Em `/tablet` fica uma versão só de controle, para um tablet na horizontal em tela cheia: relógio, os atalhos no topo e um cartão por cômodo com botões grandes de toque. A página foi desenhada para 1280×800 e escala inteira com a tela, como uma imagem: num celular deitado fica tudo menor, mas nas mesmas proporções. Os cartões se dividem em linhas para ocupar a tela toda sem rolagem, com os botões perto de quadrados, e o estado se atualiza a cada 5 segundos. Não tem edição: nomes, tipos, atalhos e rotinas continuam no painel principal. Desligar uma tomada pede confirmação, como no painel.

O botão **Tela cheia** esconde as barras do navegador. Para abrir sempre assim, adicione a página à tela inicial: ela já vem configurada para abrir em tela cheia, na horizontal.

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

Todas as respostas são JSON. O `estado` de cada dispositivo traz `status` (`online`, `instavel` ou `offline`), `canais` (`{dp: true/false}`, o último conhecido quando fora do ar), `medidas` (`potencia`, `corrente`, `tensao`, cada uma com `valor` e `unidade`, nos aparelhos que medem consumo), `energia_hoje_kwh`, `lido_em`, `ultimo_ok_em` e `fora_desde`. Cada botão (`canais`) vem com `dp`, `tipo`, `nome_proprio` (o nome definido, vazio se nenhum) e `nome` (o próprio ou, sem ele, o nome do tipo). O tipo padrão é `tomada` para tomadas e `luz` para o resto, e a lista de tipos aceitos vem em `tipos`, no `GET /api/dispositivos`.

| Método | Caminho | O que faz |
|---|---|---|
| `GET` | `/api/dispositivos` | Lista os dispositivos com o último estado lido e o resumo de quedas do dia (`?ao_vivo=1` lê na hora; `?estado=0` não traz estado) |
| `POST` | `/api/atualizar` | Lê todos os dispositivos na hora e devolve a lista |
| `GET` | `/api/dispositivos/<id>` | Um dispositivo com o estado (`?ao_vivo=1` lê na hora) |
| `GET` | `/api/historico` | Quedas registradas, da mais recente para a mais antiga (`?dispositivo=<id>`, `?limite=50`) |
| `DELETE` | `/api/historico` | Apaga o histórico de quedas de todos os dispositivos |
| `PATCH` | `/api/dispositivos/<id>` | Renomeia, define o tipo de cada botão (`"nome": ""` apaga o nome do botão) e o IP fixo (`"ip_manual": ""` volta a descobrir sozinho): `{"nome": "Sala", "canais": {"1": {"nome": "Luz", "tipo": "luz"}, "2": {"nome": "LED", "tipo": "led"}}, "ip_manual": "0.0.0.0"}` |
| `POST` | `/api/dispositivos/<id>/canais/<dp>` | `{"acao": "ligar" \| "desligar" \| "alternar"}` ou `{"ligado": true}` |
| `POST` | `/api/sincronizar` | Busca dispositivos e chaves na nuvem |
| `GET` | `/api/regras` | Lista as regras, com o resultado da última execução |
| `POST` | `/api/regras` | Cria: `{"nome": "Noite", "dispositivo": "<id>", "dp": "2", "acao": "ligar", "hora": "18:30", "dias": [0,1,2,3,4]}` |
| `PUT` | `/api/regras/<id>` | Altera campos (ex.: `{"ativa": false}`) |
| `DELETE` | `/api/regras/<id>` | Apaga |
| `POST` | `/api/regras/<id>/executar` | Executa a regra agora |
| `GET` | `/api/atalhos` | Lista os atalhos, cada um com os botões que pega agora (`alvos`) |
| `POST` | `/api/atalhos` | Cria: `{"nome": "Luzes", "icone": "💡", "acao": "alternar", "modo": "regra", "tipos": ["luz"], "dispositivos": [], "exceto": []}` ou, um por um, `{"modo": "selecao", "botoes": ["<id>|1", "<id>|2"]}` |
| `PUT` | `/api/atalhos/<id>` | Altera campos |
| `DELETE` | `/api/atalhos/<id>` | Apaga |
| `POST` | `/api/atalhos/<id>/executar` | Executa e devolve quantos deram certo e quais falharam |
| `POST` | `/api/atalhos/previa` | Mostra quais botões uma regra pega, sem salvar |
| `GET` | `/api/consumo/<id>` | Consumo por dia de uma tomada com medição (`?dias=30`, de 1 a 90), com kWh, custo, média por dia e projeção de 30 dias |
| `GET` | `/api/config` | Configurações do painel (`tarifa_kwh`) |
| `PUT` | `/api/config` | Salva a tarifa: `{"tarifa_kwh": 0.95}` (aceita vírgula) |
| `GET` | `/api/diagnostico` | Quantas vezes cada conexão foi aberta desde que o serviço subiu |
| `GET` | `/tablet` | Página de controle para tablet |
| `GET` | `/health` | Verificação de saúde |

`acao` do atalho: `ligar`, `desligar` ou `alternar`. Botões são identificados como `<id do dispositivo>|<dp>`.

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
