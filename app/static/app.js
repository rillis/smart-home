const DIAS = ['Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb', 'Dom'];
let dispositivos = [];

const $ = (sel) => document.querySelector(sel);

function el(tag, attrs = {}, ...filhos) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === 'class') e.className = v;
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null && v !== false) e.setAttribute(k, v);
  }
  for (const f of filhos.flat()) if (f !== null && f !== undefined) e.append(f);
  return e;
}

async function api(metodo, url, corpo) {
  const r = await fetch(url, {
    method: metodo,
    headers: corpo ? { 'Content-Type': 'application/json' } : {},
    body: corpo ? JSON.stringify(corpo) : undefined,
  });
  const dados = r.status === 204 ? null : await r.json().catch(() => null);
  if (!r.ok) throw new Error((dados && dados.erro) || `erro ${r.status}`);
  return dados;
}

function aviso(msg, ruim = false) {
  const a = $('#aviso');
  a.hidden = !msg;
  a.textContent = msg || '';
  a.className = 'aviso' + (ruim ? ' ruim' : '');
}

function cartaoDispositivo(d) {
  const est = d.estado || { online: false, canais: {} };
  const canais = d.canais.map((c) => {
    const ligado = est.canais[c.dp] === true;
    const btn = el('button', {
      class: 'canal' + (ligado ? ' ligado' : ''),
      disabled: est.online ? null : 'disabled',
      title: 'Ligar/desligar',
      onclick: async () => {
        btn.disabled = true;
        try {
          const novo = await api('POST', `/api/dispositivos/${d.id}/canais/${c.dp}`, { ligado: !ligado });
          d.estado = novo;
          aviso('');
        } catch (e) {
          aviso(`${d.nome}: ${e.message}`, true);
        }
        renderDispositivos();
      },
    },
    el('span', { class: 'canal-nome' }, c.nome),
    el('span', { class: 'estado' }, est.online ? (ligado ? 'ligado' : 'desligado') : '—'));
    return btn;
  });

  const detalhe = est.online
    ? `${d.ip} · v${d.versao}`
    : el('span', { class: 'erro' }, est.erro || 'fora do ar');

  return el('div', { class: 'cartao' },
    el('div', { class: 'disp-topo' },
      el('span', { class: 'ponto ' + (est.online ? 'on' : 'off') }),
      el('span', { class: 'disp-nome', title: d.produto || '' }, d.nome),
      el('button', { class: 'lapis', title: 'Renomear', onclick: () => renomear(d) }, '✎')),
    el('div', { class: 'canais' }, canais.length ? canais : el('p', { class: 'vazio' }, 'Sem botões reconhecidos')),
    el('div', { class: 'detalhe' }, detalhe));
}

function renderDispositivos() {
  const grade = $('#dispositivos');
  grade.replaceChildren(...(dispositivos.length
    ? dispositivos.map(cartaoDispositivo)
    : [el('p', { class: 'vazio' }, 'Nenhum dispositivo. Use "Sincronizar nuvem".')]));
  preencherAlvos();
}

async function carregarDispositivos() {
  try {
    const r = await api('GET', '/api/dispositivos');
    dispositivos = r.dispositivos;
    if (!r.nuvem_configurada) aviso('Credenciais da Tuya não configuradas no .env.', true);
    renderDispositivos();
  } catch (e) {
    aviso(`Não deu para carregar os dispositivos: ${e.message}`, true);
  }
}

async function renomear(d) {
  const nome = prompt('Nome do dispositivo:', d.nome);
  if (nome === null) return;
  const canais = {};
  for (const c of d.canais) {
    const n = prompt(`Nome do botão "${c.nome}":`, c.nome);
    if (n === null) return;
    canais[c.dp] = n;
  }
  try {
    await api('PATCH', `/api/dispositivos/${d.id}`, { nome, canais });
    await carregarDispositivos();
    await carregarRegras();
  } catch (e) {
    aviso(e.message, true);
  }
}

// automação

function nomeAlvo(devId, dp) {
  const d = dispositivos.find((x) => x.id === devId);
  if (!d) return 'dispositivo removido';
  const c = d.canais.find((x) => x.dp === dp);
  return `${d.nome} · ${c ? c.nome : 'botão ' + dp}`;
}

function preencherAlvos() {
  const sel = $('#form-regra select[name=alvo]');
  const atual = sel.value;
  sel.replaceChildren(...dispositivos.flatMap((d) =>
    d.canais.map((c) => el('option', { value: `${d.id}|${c.dp}` }, `${d.nome} · ${c.nome}`))));
  if (atual) sel.value = atual;
}

function textoDias(dias) {
  if (dias.length === 7) return 'todo dia';
  if (dias.join() === '0,1,2,3,4') return 'seg a sex';
  if (dias.join() === '5,6') return 'fim de semana';
  return dias.map((i) => DIAS[i]).join(', ');
}

function linhaRegra(r) {
  const ultima = r.ultima
    ? el('span', { class: r.ultima.ok ? 'detalhe' : 'detalhe erro' },
      `última: ${r.ultima.em.replace('T', ' ')} ${r.ultima.ok ? 'ok' : '— ' + r.ultima.erro}`)
    : null;
  return el('div', { class: 'cartao regra' + (r.ativa ? '' : ' inativa') },
    el('span', { class: 'regra-hora' }, r.hora),
    el('span', { class: 'regra-texto' },
      `${r.nome ? r.nome + ': ' : ''}${r.acao} ${nomeAlvo(r.dispositivo, r.dp)} (${textoDias(r.dias)})`,
      ultima ? el('br') : null, ultima),
    el('button', { class: 'sec', onclick: () => alterarRegra(r.id, { ativa: !r.ativa }) }, r.ativa ? 'Pausar' : 'Ativar'),
    el('button', { class: 'sec', title: 'Executar agora', onclick: () => executarRegra(r.id) }, 'Testar'),
    el('button', { class: 'sec', onclick: () => apagarRegra(r.id) }, 'Apagar'));
}

async function carregarRegras() {
  try {
    const { regras } = await api('GET', '/api/regras');
    regras.sort((a, b) => a.hora.localeCompare(b.hora));
    $('#regras').replaceChildren(...(regras.length
      ? regras.map(linhaRegra)
      : [el('p', { class: 'vazio' }, 'Nenhuma regra.')]));
  } catch (e) {
    aviso(`Não deu para carregar as regras: ${e.message}`, true);
  }
}

async function alterarRegra(id, mudanca) {
  try { await api('PUT', `/api/regras/${id}`, mudanca); } catch (e) { aviso(e.message, true); }
  carregarRegras();
}

async function executarRegra(id) {
  try {
    const r = await api('POST', `/api/regras/${id}/executar`);
    aviso(r.ok ? 'Regra executada.' : `Falhou: ${r.erro}`, !r.ok);
  } catch (e) { aviso(e.message, true); }
  carregarRegras();
  carregarDispositivos();
}

async function apagarRegra(id) {
  if (!confirm('Apagar esta regra?')) return;
  try { await api('DELETE', `/api/regras/${id}`); } catch (e) { aviso(e.message, true); }
  carregarRegras();
}

$('#form-regra').addEventListener('submit', async (ev) => {
  ev.preventDefault();
  const f = ev.target;
  const [dispositivo, dp] = (f.alvo.value || '|').split('|');
  const dias = [...f.querySelectorAll('.dias input:checked')].map((i) => Number(i.value));
  try {
    await api('POST', '/api/regras', {
      nome: f.nome.value, dispositivo, dp, acao: f.acao.value, hora: f.hora.value, dias,
    });
    f.nome.value = '';
    aviso('');
    carregarRegras();
  } catch (e) {
    aviso(e.message, true);
  }
});

$('#btn-atualizar').addEventListener('click', carregarDispositivos);

$('#btn-sincronizar').addEventListener('click', async (ev) => {
  const b = ev.target;
  b.disabled = true;
  try {
    const r = await api('POST', '/api/sincronizar');
    const partes = [`${r.novos.length} novos`, `${r.atualizados.length} atualizados`, `${r.removidos.length} removidos`];
    if (r.ignorados.length) partes.push(`${r.ignorados.length} ignorados`);
    aviso(`Sincronizado: ${partes.join(', ')}.`);
    await carregarDispositivos();
  } catch (e) {
    aviso(`Falha ao sincronizar: ${e.message}`, true);
  }
  b.disabled = false;
});

carregarDispositivos().then(carregarRegras);
setInterval(() => { if (!document.hidden) carregarDispositivos(); }, 15000);
