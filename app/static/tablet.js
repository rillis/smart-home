// Painel de tablet: só controle (sem edição), pensado para tela cheia na horizontal.
const FUSO = 'America/Sao_Paulo';
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const num = (v, casas) => Number(v).toLocaleString('pt-BR', { minimumFractionDigits: casas, maximumFractionDigits: casas });

const TIPO = { luz: '💡', led: '✨', tomada: '🔌', ventilador: '🌀', outro: '⚡' };

let dispositivos = [];
let atalhos = [];
let semConexao = false;
const ocupados = new Set(); // "id|dp" com comando em andamento
const executando = new Set(); // atalhos em andamento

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

function toast(msg, ok = true) {
    const t = $('toast');
    t.textContent = msg;
    t.className = `fixed bottom-8 left-1/2 -translate-x-1/2 z-50 px-5 py-3 rounded-xl text-base font-semibold shadow-lg ${ok ? 'bg-emerald-600' : 'bg-red-600'}`;
    clearTimeout(t._t);
    t._t = setTimeout(() => t.classList.add('hidden'), 3000);
}

// confirmação com botões grandes (o confirm() do navegador some em alguns modos de quiosque)
function confirmar(titulo, texto) {
    $('confirmar-titulo').textContent = titulo;
    $('confirmar-texto').textContent = texto;
    $('confirmar').classList.remove('hidden');
    return new Promise((ok) => {
        const fim = (v) => () => { $('confirmar').classList.add('hidden'); ok(v); };
        $('confirmar-sim').onclick = fim(true);
        $('confirmar-nao').onclick = fim(false);
        $('confirmar').onclick = (e) => { if (e.target.id === 'confirmar') fim(false)(); };
    });
}

// ---------- Topo ----------
function relogio() {
    const agora = new Date();
    $('relogio').textContent = agora.toLocaleTimeString('pt-BR', { timeZone: FUSO, hour: '2-digit', minute: '2-digit' });
    $('data').textContent = agora.toLocaleDateString('pt-BR', { timeZone: FUSO, weekday: 'long', day: 'numeric', month: 'long' });
}

function statusGeral() {
    const el = $('status-geral');
    if (semConexao) {
        el.className = 'text-sm font-semibold px-3 py-1.5 rounded-full border border-red-500/50 bg-red-900/40 text-red-300';
        el.textContent = 'sem conexão com o servidor';
        return;
    }
    const total = dispositivos.length;
    const on = dispositivos.filter((d) => d.estado && d.estado.status === 'online').length;
    const acesas = dispositivos.reduce((n, d) => n + d.canais.filter((c) => c.tipo !== 'tomada' && ((d.estado || {}).canais || {})[c.dp] === true).length, 0);
    const cls = on === total ? 'border-emerald-500/40 bg-emerald-900/30 text-emerald-300' : 'border-yellow-500/40 bg-yellow-900/30 text-yellow-300';
    el.className = `text-sm font-semibold px-3 py-1.5 rounded-full border ${cls}`;
    el.textContent = `${acesas} acesa${acesas === 1 ? '' : 's'} · ${on}/${total} online`;
}

// ---------- Atalhos ----------
function nomeBotao(chave) {
    const [devId, dp] = chave.split('|');
    const d = dispositivos.find((x) => x.id === devId);
    const c = d && d.canais.find((x) => x.dp === dp);
    return d ? `${d.nome} · ${c ? c.nome : dp}` : chave;
}

function renderAtalhos() {
    $('atalhos').innerHTML = atalhos.map((a) => {
        const rodando = executando.has(a.id);
        return `<button data-atalho="${esc(a.id)}" ${rodando ? 'disabled' : ''}
            class="flex items-center gap-2.5 px-4 py-3 text-base xl:px-5 xl:py-3.5 xl:text-lg rounded-2xl border border-gray-700 bg-gray-800/80 font-semibold whitespace-nowrap active:border-blue-500 active:bg-gray-700 transition ${rodando ? 'pulsar' : ''}">
            <span class="text-2xl leading-none">${esc(a.icone || '⚡')}</span>${esc(a.nome)}</button>`;
    }).join('');
}

function tomadasQueDesliga(a) {
    const ligado = (k) => {
        const [devId, dp] = k.split('|');
        const d = dispositivos.find((x) => x.id === devId);
        return !!(d && d.estado && d.estado.canais && d.estado.canais[dp] === true);
    };
    if (!(a.acao === 'desligar' || (a.acao === 'alternar' && a.alvos.some(ligado)))) return [];
    return a.alvos.filter((k) => {
        const [devId, dp] = k.split('|');
        const d = dispositivos.find((x) => x.id === devId);
        const c = d && d.canais.find((x) => x.dp === dp);
        return c && c.tipo === 'tomada';
    }).map(nomeBotao);
}

async function executarAtalho(id) {
    const a = atalhos.find((x) => x.id === id);
    if (!a) return;
    const tomadas = tomadasQueDesliga(a);
    if (tomadas.length && !(await confirmar(`${a.nome}`,
        `Vai desligar ${tomadas.length === 1 ? 'esta tomada' : 'estas tomadas'}:\n• ${tomadas.join('\n• ')}\n\nTudo o que estiver ligado nelas vai ficar sem energia.`))) return;
    executando.add(id);
    renderAtalhos();
    try {
        const r = await api('POST', `/api/atalhos/${id}/executar`);
        if (r.falhas.length) {
            const fora = [...new Set(r.falhas.map((f) => nomeBotao(f.botao).split(' · ')[0]))].join(', ');
            toast(`${a.nome}: ${r.ok} de ${r.alvos}. Fora do ar: ${fora}`, false);
        } else {
            toast(`${a.nome} ✓`);
        }
    } catch (e) {
        toast(`${a.nome}: ${e.message}`, false);
    }
    executando.delete(id);
    renderAtalhos();
    carregarDispositivos();
}

$('atalhos').addEventListener('click', (ev) => {
    const b = ev.target.closest('[data-atalho]');
    if (b && !b.disabled) executarAtalho(b.dataset.atalho);
});

// ---------- Cômodos ----------
function botaoCanal(d, c, est) {
    const m = est.medidas || {};
    const ligado = est.canais[c.dp] === true;
    const ocupado = ocupados.has(`${d.id}|${c.dp}`);
    const usavel = est.status !== 'offline';
    const cls = !usavel
        ? 'border-gray-800 bg-gray-900/40 text-gray-600'
        : ligado
            ? 'border-amber-400/70 bg-amber-400/20 text-amber-100 shadow-lg shadow-amber-500/10'
            : 'border-gray-700 bg-gray-900 text-gray-300';
    return `<button data-dev="${esc(d.id)}" data-dp="${esc(c.dp)}" data-ligado="${ligado}" ${usavel && !ocupado ? '' : 'disabled'}
        class="canal flex-1 basis-0 min-w-0 flex flex-col items-center justify-center gap-1.5 rounded-xl border-2 px-2 py-2 transition ${cls} ${ocupado ? 'pulsar' : ''} ${est.status === 'instavel' ? 'opacity-70' : ''}">
        <span class="text-4xl leading-none ${usavel && ligado ? '' : 'grayscale opacity-40'}">${TIPO[c.tipo] || '⚡'}</span>
        <span class="max-w-full truncate text-base font-semibold">${esc(c.nome)}</span>
        <span class="text-xs font-bold uppercase tracking-wider ${usavel && ligado ? 'text-amber-300' : 'text-gray-500'}">${!usavel ? 'fora do ar' : ligado ? 'ligado' : 'desligado'}${usavel && ligado && c.tipo === 'tomada' && m.potencia ? ` · ${num(m.potencia.valor, 0)} W` : ''}</span>
    </button>`;
}

function cartao(d) {
    const est = d.estado || { status: 'offline', canais: {} };
    const ponto = est.status === 'online' ? 'bg-emerald-400' : est.status === 'instavel' ? 'bg-yellow-400' : 'bg-red-500';
    const acesos = d.canais.some((c) => est.canais[c.dp] === true);
    return `<section class="comodo min-w-0 overflow-hidden flex flex-col gap-2.5 p-3 rounded-2xl border bg-gray-800/70 ${acesos ? 'border-amber-400/25' : 'border-gray-800'}">
        <div class="flex items-center gap-2 px-1">
            <span class="w-2.5 h-2.5 rounded-full shrink-0 ${ponto}"></span>
            <h2 class="flex-1 min-w-0 truncate text-lg font-semibold">${esc(d.nome)}</h2>
        </div>
        <div class="flex-1 min-h-0 flex gap-2.5">${d.canais.map((c) => botaoCanal(d, c, est)).join('')}</div>
    </section>`;
}

// quantas linhas usar para os botões ficarem perto de quadrados na tela
function numeroLinhas(total) {
    const el = $('comodos');
    return Math.max(1, Math.min(total, Math.round(Math.sqrt((total * el.clientHeight) / Math.max(1, el.clientWidth)))));
}

// divide os cômodos (na ordem) em linhas com quantidades de botões o mais parecidas possível
function dividirEmLinhas(itens, k) {
    const pesos = itens.map((d) => Math.max(1, d.canais.length));
    const n = pesos.length;
    k = Math.min(k, n);
    const soma = [0];
    pesos.forEach((p) => soma.push(soma[soma.length - 1] + p));
    // melhor[j][i]: menor "maior linha" usando j linhas para os i primeiros
    const melhor = Array.from({ length: k + 1 }, () => Array(n + 1).fill(Infinity));
    const corte = Array.from({ length: k + 1 }, () => Array(n + 1).fill(0));
    melhor[0][0] = 0;
    for (let j = 1; j <= k; j++) {
        for (let i = j; i <= n; i++) {
            for (let c = j - 1; c < i; c++) {
                const v = Math.max(melhor[j - 1][c], soma[i] - soma[c]);
                if (v < melhor[j][i]) { melhor[j][i] = v; corte[j][i] = c; }
            }
        }
    }
    const linhas = [];
    for (let j = k, i = n; j > 0; j--) {
        const c = corte[j][i];
        linhas.unshift(itens.slice(c, i));
        i = c;
    }
    return linhas;
}

function renderDispositivos() {
    const com = dispositivos.filter((d) => d.canais.length);
    if (!com.length) {
        $('comodos').innerHTML = '<p class="m-auto text-gray-500 text-lg">Nenhum dispositivo. Sincronize no painel principal.</p>';
    } else {
        const total = com.reduce((n, d) => n + d.canais.length, 0);
        $('comodos').innerHTML = dividirEmLinhas(com, numeroLinhas(total))
            .map((linha) => {
                const colunas = linha.map((d) => `minmax(0, ${d.canais.length}fr)`).join(' ');
                return `<div class="flex-1 min-h-[150px] grid gap-3" style="grid-template-columns: ${colunas}">${linha.map(cartao).join('')}</div>`;
            }).join('');
    }
    statusGeral();
}

async function carregarDispositivos() {
    try {
        const r = await api('GET', '/api/dispositivos');
        dispositivos = r.dispositivos;
        semConexao = false;
    } catch (e) {
        semConexao = true;
    }
    renderDispositivos();
}

async function carregarAtalhos() {
    try {
        atalhos = (await api('GET', '/api/atalhos')).atalhos;
        renderAtalhos();
    } catch (e) { /* tenta de novo no próximo ciclo */ }
}

$('comodos').addEventListener('click', async (ev) => {
    const b = ev.target.closest('button.canal');
    if (!b || b.disabled) return;
    const d = dispositivos.find((x) => x.id === b.dataset.dev);
    const c = d && d.canais.find((x) => x.dp === b.dataset.dp);
    if (!c) return;
    const desligando = b.dataset.ligado === 'true';
    if (desligando && c.tipo === 'tomada' && !(await confirmar(`Desligar ${d.nome} · ${c.nome}?`,
        'Tudo o que estiver ligado nesta tomada vai ficar sem energia.'))) return;
    const chave = `${d.id}|${c.dp}`;
    ocupados.add(chave);
    renderDispositivos();
    try {
        d.estado = await api('POST', `/api/dispositivos/${d.id}/canais/${c.dp}`, { ligado: !desligando });
    } catch (e) {
        toast(`${d.nome}: ${e.message}`, false);
    }
    ocupados.delete(chave);
    renderDispositivos();
});

// ---------- Tela cheia ----------
function botaoTelaCheia() {
    const pode = document.fullscreenEnabled || document.webkitFullscreenEnabled;
    const cheia = document.fullscreenElement || document.webkitFullscreenElement;
    $('btn-tela-cheia').classList.toggle('hidden', !pode || !!cheia);
}
$('btn-tela-cheia').addEventListener('click', () => {
    const raiz = document.documentElement;
    (raiz.requestFullscreen || raiz.webkitRequestFullscreen).call(raiz);
});
document.addEventListener('fullscreenchange', () => { botaoTelaCheia(); setTimeout(renderDispositivos, 100); });
document.addEventListener('webkitfullscreenchange', botaoTelaCheia);
window.addEventListener('resize', renderDispositivos);

botaoTelaCheia();
relogio();
setInterval(relogio, 1000);
carregarDispositivos().then(carregarAtalhos);
setInterval(() => { if (!document.hidden && !ocupados.size) carregarDispositivos(); }, 5000);
setInterval(() => { if (!document.hidden) carregarAtalhos(); }, 60000);
// ao voltar para a tela (tablet acordou), atualiza na hora
document.addEventListener('visibilitychange', () => { if (!document.hidden) carregarDispositivos(); });
