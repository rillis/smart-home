const FUSO = 'America/Sao_Paulo';
const DIAS = ['Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb', 'Dom'];
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

let dispositivos = [];
let rotinas = [];
let carregadoEm = 0;
const ocupados = new Set(); // "id|dp" com comando em andamento

const COR = {
    ok: 'bg-emerald-900/60 text-emerald-300', aviso: 'bg-yellow-900/60 text-yellow-300',
    erro: 'bg-red-900/60 text-red-300', info: 'bg-blue-900/60 text-blue-300', neutro: 'bg-gray-700/60 text-gray-300',
};
const selo = (nivel, texto, tit = '') =>
    `<span class="inline-block whitespace-nowrap text-xs font-semibold px-2 py-0.5 rounded ${COR[nivel]}" title="${esc(tit || texto)}">${esc(texto)}</span>`;

function toast(msg, ok = true) {
    const t = $('toast');
    t.textContent = msg;
    t.className = `fixed bottom-6 left-1/2 -translate-x-1/2 z-50 px-4 py-2 rounded-lg text-sm font-semibold shadow-lg ${ok ? 'bg-emerald-600' : 'bg-red-600'}`;
    clearTimeout(t._t);
    t._t = setTimeout(() => t.classList.add('hidden'), 3000);
}

function aviso(msg) {
    $('aviso').textContent = msg || '';
    $('aviso').classList.toggle('hidden', !msg);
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

// ---------- Topo ----------
function relogio() {
    const agora = new Date();
    const h = Number(agora.toLocaleString('en-US', { timeZone: FUSO, hour: 'numeric', hour12: false }));
    const oi = h < 5 ? 'Boa madrugada' : h < 12 ? 'Bom dia' : h < 18 ? 'Boa tarde' : 'Boa noite';
    const data = agora.toLocaleDateString('pt-BR', { timeZone: FUSO, weekday: 'long', day: 'numeric', month: 'long' });
    $('saudacao').textContent = `${oi} · ${data}`;
    $('relogio').textContent = agora.toLocaleTimeString('pt-BR', { timeZone: FUSO, hour: '2-digit', minute: '2-digit' });
    if (carregadoEm) {
        const s = Math.round((Date.now() - carregadoEm) / 1000);
        $('atualizado').textContent = s < 5 ? 'Atualizado agora' : `Atualizado há ${s}s`;
    }
}

function statusGeral() {
    const el = $('status-geral');
    const total = dispositivos.length;
    const on = dispositivos.filter((d) => d.estado && d.estado.status === 'online').length;
    const acesas = dispositivos.reduce((n, d) => n + Object.values((d.estado || {}).canais || {}).filter((v) => v === true).length, 0);
    const cls = !total ? 'border-gray-700 text-gray-400' : on === total
        ? 'border-emerald-500/40 bg-emerald-900/30 text-emerald-300'
        : 'border-yellow-500/40 bg-yellow-900/30 text-yellow-300';
    el.className = `text-sm font-semibold px-3 py-1.5 rounded-full border cursor-default ${cls}`;
    el.textContent = total ? `${on}/${total} online · ${acesas} acesa${acesas === 1 ? '' : 's'}` : 'sem dispositivos';
}

// ---------- Abas ----------
function abrirAba(nome) {
    if (!['dispositivos', 'rotinas'].includes(nome)) nome = 'dispositivos';
    document.querySelectorAll('.painel').forEach((p) => p.classList.toggle('hidden', p.id !== `aba-${nome}`));
    document.querySelectorAll('.aba').forEach((b) => {
        const ativa = b.dataset.aba === nome;
        b.className = `aba px-3 py-1.5 rounded-lg text-sm font-semibold transition-colors ${ativa ? 'bg-blue-600 text-white' : 'text-gray-300 hover:bg-gray-700 hover:text-white'}`;
    });
    if (location.hash !== `#${nome}`) history.replaceState(null, '', `#${nome}`);
}

// ---------- Dispositivos ----------
const TIPO = {
    luz: { icone: '💡', nome: 'Luz' },
    led: { icone: '✨', nome: 'LED' },
    tomada: { icone: '🔌', nome: 'Tomada' },
    ventilador: { icone: '🌀', nome: 'Ventilador' },
    outro: { icone: '⚡', nome: 'Outro' },
};
let tipos = Object.keys(TIPO);
const infoTipo = (t) => TIPO[t] || { icone: '⚡', nome: t };

function botaoCanal(d, c) {
    const est = d.estado || { status: 'offline', canais: {} };
    const ligado = est.canais[c.dp] === true;
    const chave = `${d.id}|${c.dp}`;
    const ocupado = ocupados.has(chave);
    const usavel = est.status !== 'offline';
    const base = 'canal w-full flex items-center gap-3 p-3 rounded-lg border text-left transition-all';
    const cls = !usavel
        ? 'border-gray-700/50 bg-gray-900/40 text-gray-500 cursor-not-allowed'
        : est.status === 'instavel'
            ? `border-yellow-500/30 bg-gray-900 text-gray-400 hover:border-yellow-400 ${ligado ? 'opacity-80' : ''}`
        : ligado
            ? 'border-amber-400/60 bg-amber-400/15 text-amber-100 shadow-lg shadow-amber-500/10 hover:border-amber-300'
            : 'border-gray-700 bg-gray-900 text-gray-300 hover:border-blue-500 hover:text-blue-300';
    return `<button data-dev="${esc(d.id)}" data-dp="${esc(c.dp)}" data-ligado="${ligado}" ${usavel && !ocupado ? '' : 'disabled'}
        class="${base} ${cls} ${ocupado ? 'pulsar' : ''}" title="${ligado ? 'Desligar' : 'Ligar'}">
        <span class="text-xl ${ligado ? '' : 'grayscale opacity-50'}" title="${esc(infoTipo(c.tipo).nome)}">${infoTipo(c.tipo).icone}</span>
        <span class="flex-1 min-w-0 leading-tight">
            <span class="block font-medium truncate">${esc(c.nome)}</span>
            ${c.nome_proprio ? `<span class="block text-xs opacity-60">${esc(infoTipo(c.tipo).nome)}</span>` : ''}
        </span>
        <span class="relative w-10 h-5 rounded-full shrink-0 transition-colors ${ligado ? 'bg-amber-400' : 'bg-gray-700'}">
            <span class="absolute top-0.5 w-4 h-4 rounded-full bg-white shadow transition-all ${ligado ? 'left-5' : 'left-0.5'}"></span>
        </span>
    </button>`;
}

const hora = (iso) => (iso ? iso.slice(11, 16) : '');
function duracaoTexto(seg) {
    if (seg == null) return '';
    if (seg < 60) return `${seg}s`;
    const m = Math.round(seg / 60);
    return m < 60 ? `${m} min` : `${Math.floor(m / 60)}h${String(m % 60).padStart(2, '0')}`;
}

function linhaStatus(d, est) {
    if (est.status === 'online') return `${esc(d.ip)} · v${esc(d.versao)}`;
    if (est.status === 'instavel') return `sem resposta desde ${hora(est.fora_desde)} · mostrando o último estado`;
    return est.fora_desde ? `fora do ar desde ${hora(est.fora_desde)}` : esc(est.erro || 'sem resposta');
}

// tag de status com o número de quedas do dia; clicar abre o histórico
function tagStatus(d, est) {
    const [nivel, texto] = est.status === 'online' ? ['ok', 'online']
        : est.status === 'instavel' ? ['aviso', 'instável'] : ['erro', 'offline'];
    const q = d.quedas || {};
    const u = q.ultima;
    let dica = est.status === 'online' ? '' : (est.erro || '');
    if (q.hoje) {
        const fim = u && u.fim ? ` (${duracaoTexto(u.segundos)})` : ' (em andamento)';
        dica = `Caiu ${q.hoje}× hoje · última às ${hora(u && u.inicio)}${fim}${dica ? '\n' + dica : ''}`;
    }
    dica = `${dica ? dica + '\n' : ''}Clique para ver o histórico de quedas`;
    const numero = q.hoje
        ? `<span class="ml-1.5 px-1.5 rounded-full bg-black/30 tabular-nums">${q.hoje}</span>` : '';
    return `<button data-historico="${esc(d.id)}" title="${esc(dica)}"
        class="inline-flex items-center whitespace-nowrap text-xs font-semibold px-2 py-0.5 rounded ${COR[nivel]} hover:brightness-125">${texto}${numero}</button>`;
}

const num = (v, casas) => Number(v).toLocaleString('pt-BR', { minimumFractionDigits: casas, maximumFractionDigits: casas });

function linhaMedidas(d, est) {
    const m = est.medidas || {};
    if (!m.potencia) {
        return d.tem_medicao
            ? `<button data-consumo="${esc(d.id)}" class="text-left text-xs text-gray-500 hover:text-blue-400">📊 Ver consumo por dia</button>` : '';
    }
    const partes = [`<span class="text-gray-100 font-semibold">${num(m.potencia.valor, 1)} W</span>`];
    if (m.corrente) partes.push(`${num(m.corrente.valor, 2)} A`);
    if (m.tensao) partes.push(`${num(m.tensao.valor, 0)} V`);
    const hoje = est.energia_hoje_kwh != null
        ? `<span title="Estimado a partir da potência lida desde a meia-noite">hoje ≈ ${num(est.energia_hoje_kwh, 2)} kWh</span>` : '';
    return `<button data-consumo="${esc(d.id)}" title="Ver consumo por dia e custo"
        class="w-full flex flex-wrap items-center gap-x-3 gap-y-1 text-left text-xs text-gray-400 px-3 py-2 rounded-lg bg-gray-900/60 border border-gray-700/60 hover:border-blue-500 transition">
        <span>⚡ ${partes.join(' · ')}</span><span class="ml-auto flex items-center gap-2">${hoje}<span class="text-blue-400">📊</span></span></button>`;
}

function cartao(d) {
    const est = d.estado || { status: 'offline', canais: {}, erro: 'sem leitura' };
    const status = tagStatus(d, est);
    const borda = est.status === 'online' ? 'border-gray-700' : est.status === 'instavel' ? 'border-yellow-500/30' : 'border-red-500/30';
    const canais = d.canais.length
        ? d.canais.map((c) => botaoCanal(d, c)).join('')
        : '<p class="text-sm text-gray-500">Nenhum botão reconhecido.</p>';
    return `<div class="flex flex-col gap-3 bg-gray-800 p-4 rounded-xl border ${borda}">
        <div class="flex items-center gap-3">
            <div class="min-w-0 flex-1">
                <h3 class="font-semibold text-gray-100 truncate" title="${esc(d.produto || '')}">${esc(d.nome)}</h3>
                <p class="text-xs text-gray-500 truncate" title="${esc(est.erro || '')}">${linhaStatus(d, est)}</p>
            </div>
            ${status}
            <button class="btn-mini" data-renomear="${esc(d.id)}" title="Editar nomes e tipos">✎</button>
        </div>
        <div class="flex flex-col gap-2">${canais}</div>
        ${linhaMedidas(d, est)}
    </div>`;
}

function renderDispositivos() {
    $('dispositivos').innerHTML = dispositivos.length
        ? dispositivos.map(cartao).join('')
        : `<div class="sm:col-span-2 lg:col-span-3 text-center text-gray-500 py-10 rounded-xl border border-dashed border-gray-700">
               Nenhum dispositivo. Clique em <b>☁ Sincronizar nuvem</b>.</div>`;
    statusGeral();
}

async function carregarDispositivos() {
    try {
        const r = await api('GET', '/api/dispositivos');
        dispositivos = r.dispositivos;
        if (r.tipos) {
            tipos = r.tipos.map((t) => t.id);
            r.tipos.forEach((t) => { if (TIPO[t.id]) TIPO[t.id].nome = t.nome; else TIPO[t.id] = { icone: '⚡', nome: t.nome }; });
        }
        carregadoEm = Date.now();
        aviso(r.nuvem_configurada ? '' : 'Credenciais da Tuya não configuradas no .env: a sincronização com a nuvem não vai funcionar.');
        renderDispositivos();
        renderRotinas();
        relogio();
    } catch (e) {
        aviso(`Não deu para carregar os dispositivos: ${e.message}`);
    }
}

$('dispositivos').addEventListener('click', async (ev) => {
    const ren = ev.target.closest('[data-renomear]');
    if (ren) return abrirRenomear(ren.dataset.renomear);
    const hist = ev.target.closest('[data-historico]');
    if (hist) return abrirHistorico(hist.dataset.historico);
    const cons = ev.target.closest('[data-consumo]');
    if (cons) return abrirConsumo(cons.dataset.consumo);
    const b = ev.target.closest('button.canal');
    if (!b || b.disabled) return;
    const d = dispositivos.find((x) => x.id === b.dataset.dev);
    const c = d.canais.find((x) => x.dp === b.dataset.dp);
    const desligando = b.dataset.ligado === 'true';
    if (desligando && c && c.tipo === 'tomada'
        && !confirm(`Desligar a tomada "${d.nome} · ${c.nome}"?\n\nTudo o que estiver ligado nela vai ficar sem energia.`)) return;
    const chave = `${b.dataset.dev}|${b.dataset.dp}`;
    ocupados.add(chave);
    renderDispositivos();
    try {
        d.estado = await api('POST', `/api/dispositivos/${d.id}/canais/${b.dataset.dp}`, { ligado: b.dataset.ligado !== 'true' });
    } catch (e) {
        toast(`${d.nome}: ${e.message}`, false);
        carregarDispositivos();
    }
    ocupados.delete(chave);
    renderDispositivos();
});

// ---------- Histórico de quedas ----------
async function abrirHistorico(id) {
    const d = dispositivos.find((x) => x.id === id);
    $('historico-titulo').textContent = `Quedas · ${d ? d.nome : ''}`;
    $('historico-lista').innerHTML = '<p class="text-sm text-gray-500">Carregando…</p>';
    $('modal-historico').classList.remove('hidden');
    try {
        const { eventos } = await api('GET', `/api/historico?dispositivo=${encodeURIComponent(id)}&limite=50`);
        $('historico-lista').innerHTML = eventos.length ? eventos.map((e) => `
            <div class="flex items-center gap-3 py-2 border-b border-gray-700/60 text-sm">
                <span class="tabular-nums text-gray-300 w-28 shrink-0">${esc(e.inicio.slice(8, 10))}/${esc(e.inicio.slice(5, 7))} ${hora(e.inicio)}</span>
                <span class="flex-1 text-gray-400 truncate" title="${esc(e.erro || '')}">${esc(e.erro || '')}</span>
                ${e.fim ? selo('neutro', duracaoTexto(e.segundos)) : selo('erro', 'em andamento')}
            </div>`).join('') : '<p class="text-sm text-gray-500">Nenhuma queda registrada.</p>';
    } catch (e) {
        $('historico-lista').innerHTML = `<p class="text-sm text-red-300">${esc(e.message)}</p>`;
    }
}
$('historico-fechar').addEventListener('click', () => $('modal-historico').classList.add('hidden'));

$('btn-zerar-quedas').addEventListener('click', async () => {
    if (!confirm('Apagar o histórico de quedas de todos os dispositivos?')) return;
    try {
        const r = await api('DELETE', '/api/historico');
        toast(r.apagados ? `Histórico zerado (${r.apagados} queda${r.apagados === 1 ? '' : 's'} apagada${r.apagados === 1 ? '' : 's'})` : 'O histórico já estava vazio');
        await carregarDispositivos();
    } catch (e) {
        toast(e.message, false);
    }
});

// ---------- Renomear ----------
let renomeando = null;

function abrirRenomear(id) {
    renomeando = dispositivos.find((d) => d.id === id);
    if (!renomeando) return;
    const f = $('form-nome');
    f.nome.value = renomeando.nome;
    $('nomes-canais').innerHTML = renomeando.canais.map((c, i) => `
        <div class="grid grid-cols-[1fr_9rem] gap-2" data-dp="${esc(c.dp)}">
            <label class="text-sm text-gray-400">Botão ${i + 1} <span class="text-gray-500">(opcional)</span><input name="canal-nome" maxlength="60" class="campo mt-1" value="${esc(c.nome_proprio)}" placeholder="${esc(infoTipo(c.tipo).nome)}"></label>
            <label class="text-sm text-gray-400">Tipo<select name="canal-tipo" class="campo mt-1">
                ${tipos.map((t) => `<option value="${esc(t)}" ${t === c.tipo ? 'selected' : ''}>${infoTipo(t).icone} ${esc(infoTipo(t).nome)}</option>`).join('')}
            </select></label>
        </div>`).join('');
    // sem nome próprio, o botão usa o nome do tipo: o placeholder acompanha o tipo escolhido
    $('nomes-canais').querySelectorAll('[data-dp]').forEach((linha) => {
        const sel = linha.querySelector('[name=canal-tipo]');
        sel.addEventListener('change', () => { linha.querySelector('[name=canal-nome]').placeholder = infoTipo(sel.value).nome; });
    });
    f.ip_manual.value = renomeando.ip_manual || '';
    f.ip_manual.placeholder = renomeando.ip && !renomeando.ip_manual ? `${renomeando.ip} (descoberto)` : 'descoberto automaticamente';
    $('nome-nuvem').textContent = `Nome no app: ${renomeando.nome_nuvem} · ${renomeando.produto || ''}`;
    $('modal-nome').classList.remove('hidden');
    f.nome.focus();
}

$('form-nome').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const canais = {};
    $('nomes-canais').querySelectorAll('[data-dp]').forEach((linha) => {
        canais[linha.dataset.dp] = {
            nome: linha.querySelector('[name=canal-nome]').value,
            tipo: linha.querySelector('[name=canal-tipo]').value,
        };
    });
    try {
        await api('PATCH', `/api/dispositivos/${renomeando.id}`, { nome: ev.target.nome.value, canais, ip_manual: ev.target.ip_manual.value.trim() });
        $('modal-nome').classList.add('hidden');
        toast('Salvo');
        carregarDispositivos();
    } catch (e) {
        toast(e.message, false);
    }
});
$('nome-cancelar').addEventListener('click', () => $('modal-nome').classList.add('hidden'));

// ---------- Rotinas ----------
function nomeAlvo(devId, dp) {
    const d = dispositivos.find((x) => x.id === devId);
    if (!d) return 'dispositivo removido';
    const c = d.canais.find((x) => x.dp === dp);
    return `${d.nome} · ${c ? c.nome : 'botão ' + dp}`;
}

function textoDias(dias) {
    const j = dias.join();
    if (dias.length === 7) return 'todo dia';
    if (j === '0,1,2,3,4') return 'seg a sex';
    if (j === '5,6') return 'fim de semana';
    return dias.map((i) => DIAS[i]).join(', ');
}

function linhaRotina(r) {
    const ult = r.ultima;
    const resultado = ult
        ? (ult.ok ? selo('ok', `ok ${ult.em.slice(5, 16).replace('T', ' ')}`)
            : selo('erro', `falhou ${ult.em.slice(5, 16).replace('T', ' ')}`, ult.erro))
        : '';
    return `<div class="flex flex-wrap items-center gap-4 bg-gray-800 p-4 rounded-xl border border-gray-700 ${r.ativa ? '' : 'opacity-50'}">
        <div class="text-2xl font-semibold tabular-nums w-20">${esc(r.hora)}</div>
        <div class="min-w-0 flex-1">
            <div class="font-semibold truncate">${esc(r.nome || nomeAlvo(r.dispositivo, r.dp))}</div>
            <div class="text-sm text-gray-400 truncate">
                ${r.acao === 'ligar' ? selo('info', 'ligar') : selo('neutro', 'desligar')}
                ${r.nome ? esc(nomeAlvo(r.dispositivo, r.dp)) + ' · ' : ''}${esc(textoDias(r.dias))}
            </div>
        </div>
        ${resultado}
        ${r.ativa ? '' : selo('aviso', 'pausada')}
        <div class="flex gap-1.5">
            <button class="btn-mini" data-acao="pausar" data-id="${esc(r.id)}" title="${r.ativa ? 'Pausar' : 'Ativar'}">${r.ativa ? '⏸' : '▶'}</button>
            <button class="btn-mini" data-acao="executar" data-id="${esc(r.id)}" title="Executar agora">⚡</button>
            <button class="btn-mini" data-acao="editar" data-id="${esc(r.id)}" title="Editar">✎</button>
            <button class="btn-mini hover:!border-red-500 hover:!text-red-300" data-acao="apagar" data-id="${esc(r.id)}" title="Apagar">✕</button>
        </div>
    </div>`;
}

function renderRotinas() {
    $('qtd-rotinas').textContent = rotinas.length ? `(${rotinas.length})` : '';
    $('rotinas').innerHTML = rotinas.length
        ? rotinas.map(linhaRotina).join('')
        : `<div class="text-center text-gray-500 py-10 rounded-xl border border-dashed border-gray-700">
               Nenhuma rotina. Crie uma para ligar ou desligar uma luz num horário.</div>`;
}

async function carregarRotinas() {
    try {
        rotinas = (await api('GET', '/api/regras')).regras.sort((a, b) => a.hora.localeCompare(b.hora));
        renderRotinas();
    } catch (e) {
        aviso(`Não deu para carregar as rotinas: ${e.message}`);
    }
}

$('rotinas').addEventListener('click', async (ev) => {
    const b = ev.target.closest('button[data-acao]');
    if (!b) return;
    const r = rotinas.find((x) => x.id === b.dataset.id);
    try {
        if (b.dataset.acao === 'pausar') {
            await api('PUT', `/api/regras/${r.id}`, { ativa: !r.ativa });
            toast(r.ativa ? 'Rotina pausada' : 'Rotina ativada');
        } else if (b.dataset.acao === 'executar') {
            const disp = dispositivos.find((x) => x.id === r.dispositivo);
            const canal = disp && disp.canais.find((x) => x.dp === r.dp);
            if (r.acao === 'desligar' && canal && canal.tipo === 'tomada'
                && !confirm(`Desligar agora a tomada "${disp.nome} · ${canal.nome}"?\n\nTudo o que estiver ligado nela vai ficar sem energia.`)) return;
            b.disabled = true;
            const res = await api('POST', `/api/regras/${r.id}/executar`);
            toast(res.ok ? 'Rotina executada' : `Falhou: ${res.erro}`, res.ok);
            carregarDispositivos();
        } else if (b.dataset.acao === 'editar') {
            return abrirRotina(r);
        } else if (b.dataset.acao === 'apagar') {
            if (!confirm(`Apagar a rotina das ${r.hora}?`)) return;
            await api('DELETE', `/api/regras/${r.id}`);
            toast('Rotina apagada');
        }
    } catch (e) {
        toast(e.message, false);
    }
    carregarRotinas();
});

// modal de rotina
let editando = null;

function marcarDias(dias) {
    $('dias').querySelectorAll('input').forEach((i) => { i.checked = dias.includes(Number(i.value)); });
}

$('dias').innerHTML = DIAS.map((d, i) =>
    `<label class="dia cursor-pointer"><input type="checkbox" value="${i}" class="sr-only">
        <span class="block text-center text-xs font-semibold py-2 rounded-lg border border-gray-700 bg-gray-900 text-gray-400 hover:border-blue-500">${d}</span></label>`).join('');

document.querySelectorAll('[data-dias]').forEach((b) =>
    b.addEventListener('click', () => marcarDias(b.dataset.dias.split(',').map(Number))));

function abrirRotina(r = null) {
    const alvos = dispositivos.flatMap((d) => d.canais.map((c) => [`${d.id}|${c.dp}`, `${d.nome} · ${c.nome}`]));
    if (!alvos.length) return toast('Nenhuma luz disponível. Sincronize a nuvem primeiro.', false);
    editando = r;
    const f = $('form-rotina');
    $('modal-titulo').textContent = r ? 'Editar rotina' : 'Nova rotina';
    f.alvo.innerHTML = alvos.map(([v, t]) => `<option value="${esc(v)}">${esc(t)}</option>`).join('');
    f.nome.value = r ? r.nome : '';
    f.alvo.value = r ? `${r.dispositivo}|${r.dp}` : alvos[0][0];
    f.acao.value = r ? r.acao : 'ligar';
    f.hora.value = r ? r.hora : '';
    f.ativa.checked = r ? r.ativa : true;
    marcarDias(r ? r.dias : [0, 1, 2, 3, 4, 5, 6]);
    $('modal').classList.remove('hidden');
    f.nome.focus();
}

$('btn-nova-rotina').addEventListener('click', () => abrirRotina());
$('modal-cancelar').addEventListener('click', () => $('modal').classList.add('hidden'));

$('form-rotina').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const f = ev.target;
    const [dispositivo, dp] = f.alvo.value.split('|');
    const dias = [...$('dias').querySelectorAll('input:checked')].map((i) => Number(i.value));
    if (!dias.length) return toast('Escolha pelo menos um dia', false);
    const corpo = { nome: f.nome.value, dispositivo, dp, acao: f.acao.value, hora: f.hora.value, dias, ativa: f.ativa.checked };
    const disp = dispositivos.find((x) => x.id === dispositivo);
    const canal = disp && disp.canais.find((x) => x.dp === dp);
    if (corpo.acao === 'desligar' && canal && canal.tipo === 'tomada'
        && !confirm(`Esta rotina vai desligar a tomada "${disp.nome} · ${canal.nome}" sozinha, às ${corpo.hora}. Salvar mesmo assim?`)) return;
    try {
        if (editando) await api('PUT', `/api/regras/${editando.id}`, corpo);
        else await api('POST', '/api/regras', corpo);
        $('modal').classList.add('hidden');
        toast(editando ? 'Rotina salva' : 'Rotina criada');
        carregarRotinas();
    } catch (e) {
        toast(e.message, false);
    }
});

// fecha modais com Esc ou clicando fora
document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') ['modal', 'modal-nome', 'modal-historico'].forEach((id) => $(id).classList.add('hidden'));
});
['modal', 'modal-nome', 'modal-historico'].forEach((id) => $(id).addEventListener('click', (e) => {
    if (e.target.id === id) $(id).classList.add('hidden');
}));

// ---------- Topo: ações ----------
$('btn-atualizar').addEventListener('click', async (ev) => {
    const b = ev.currentTarget;
    b.disabled = true;
    b.classList.add('pulsar');
    try {
        await api('POST', '/api/atualizar');
    } catch (e) {
        toast(e.message, false);
    }
    await carregarDispositivos();
    carregarRotinas();
    b.disabled = false;
    b.classList.remove('pulsar');
});

$('btn-sincronizar').addEventListener('click', async (ev) => {
    const b = ev.currentTarget;
    b.disabled = true;
    b.classList.add('pulsar');
    try {
        const r = await api('POST', '/api/sincronizar');
        const partes = [`${r.novos.length} novo(s)`, `${r.atualizados.length} atualizado(s)`, `${r.removidos.length} removido(s)`];
        if (r.ignorados.length) partes.push(`${r.ignorados.length} ignorado(s)`);
        toast(`Sincronizado: ${partes.join(', ')}`);
        await carregarDispositivos();
    } catch (e) {
        toast(`Falha ao sincronizar: ${e.message}`, false);
    }
    b.disabled = false;
    b.classList.remove('pulsar');
});

document.querySelectorAll('.aba').forEach((b) => b.addEventListener('click', () => abrirAba(b.dataset.aba)));
window.addEventListener('hashchange', () => abrirAba(location.hash.slice(1)));

// ---------- Consumo ----------
const brl = (v) => Number(v).toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });
const diaCurto = (iso) => `${iso.slice(8, 10)}/${iso.slice(5, 7)}`;
let consumoDev = null;
let consumoDias = 30;
let consumoDados = null;

function passoBonito(max, alvoTicks = 4) {
    // passo "redondo" (1, 2 ou 5 × 10^n) que dá ~4 linhas de grade
    const bruto = max / alvoTicks;
    const pot = 10 ** Math.floor(Math.log10(bruto));
    const n = bruto / pot;
    return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * pot;
}

function barraArredondada(x, y, w, h, r) {
    // topo arredondado (4px), base reta na linha de base
    r = Math.min(r, w / 2, h);
    return `M${x},${y + h} V${y + r} Q${x},${y} ${x + r},${y} H${x + w - r} Q${x + w},${y} ${x + w},${y + r} V${y + h} Z`;
}

function desenharGrafico(dados) {
    const el = $('consumo-grafico');
    const dias = dados.dias;
    if (!dias.length) {
        el.innerHTML = '<p class="text-sm text-gray-500 py-10 text-center rounded-xl border border-dashed border-gray-700">Ainda sem dados de consumo. A contagem começa quando a tomada fica online no painel.</p>';
        return;
    }
    // desenha na largura real do contêiner: o texto fica sempre com 11px, também no celular
    const W = Math.max(300, Math.round(el.clientWidth || 640));
    const H = W < 480 ? 200 : 230, esq = 40, dir = 8, topo = 22, base = 28;
    const pw = W - esq - dir, ph = H - topo - base;
    const max = Math.max(...dias.map((d) => d.kwh), 0.001);
    const passo = passoBonito(max);
    const teto = Math.ceil(max / passo) * passo;
    const y = (v) => topo + ph - (v / teto) * ph;
    const slot = pw / dias.length;
    const bw = Math.max(2, Math.min(24, slot - 2));          // ≤ 24px, com folga entre barras
    const casas = Math.max(0, Math.ceil(-Math.log10(passo) - 1e-9));   // 0,005 → 3 casas; 0,5 → 1; 2 → 0
    // datas espaçadas ~52px, contadas a partir da última (hoje), para nunca encavalar
    const passoRotulo = Math.max(1, Math.ceil(dias.length / Math.max(2, Math.floor(pw / 52))));

    let grade = '';
    for (let v = 0; v <= teto + 1e-9; v += passo) {
        grade += `<line x1="${esq}" x2="${W - dir}" y1="${y(v)}" y2="${y(v)}" stroke="#374151" stroke-width="1"/>
            <text x="${esq - 6}" y="${y(v) + 4}" text-anchor="end" font-size="11" fill="#9ca3af">${num(v, casas)}</text>`;
    }
    const barras = dias.map((d, i) => {
        const cx = esq + slot * i + slot / 2;
        const h = Math.max(0, (d.kwh / teto) * ph);
        const rot = ((dias.length - 1 - i) % passoRotulo === 0)
            ? `<text x="${cx}" y="${H - 9}" text-anchor="middle" font-size="11" fill="#9ca3af">${d.parcial ? 'hoje' : diaCurto(d.dia)}</text>` : '';
        return `<g class="barra" data-i="${i}">
            <rect x="${esq + slot * i}" y="${topo}" width="${slot}" height="${ph}" fill="transparent"/>
            ${h > 0 ? `<path d="${barraArredondada(cx - bw / 2, y(d.kwh), bw, h, 4)}" fill="#3b82f6" fill-opacity="${d.parcial ? 0.45 : 1}"/>` : ''}
            ${rot}</g>`;
    }).join('');
    el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" class="block select-none" role="img"
        aria-label="Consumo em kWh por dia">${grade}
        <line x1="${esq}" x2="${W - dir}" y1="${y(0)}" y2="${y(0)}" stroke="#6b7280" stroke-width="1"/>${barras}
        <text x="${esq - 6}" y="11" text-anchor="end" font-size="11" fill="#6b7280">kWh</text></svg>`;

    // tooltip por barra (mouse e toque)
    const tip = $('consumo-tooltip');
    const mostrar = (g) => {
        const d = dias[Number(g.dataset.i)];
        el.querySelectorAll('.barra path').forEach((p) => p.setAttribute('fill', '#3b82f6'));
        const p = g.querySelector('path');
        if (p) p.setAttribute('fill', '#60a5fa');
        tip.innerHTML = `<div class="text-gray-400">${diaCurto(d.dia)}${d.parcial ? ' · hoje, até agora' : ''}</div>
            <div class="text-gray-100 font-semibold">${num(d.kwh, 2)} kWh</div>
            <div class="text-gray-300">${dados.tarifa_kwh ? brl(d.custo) : 'sem tarifa'}</div>`;
        tip.classList.remove('hidden');
        const caixa = el.getBoundingClientRect();
        const r = g.querySelector('rect').getBoundingClientRect();
        const x = r.left - caixa.left + r.width / 2;
        tip.style.left = `${Math.min(Math.max(x - tip.offsetWidth / 2, 0), caixa.width - tip.offsetWidth)}px`;
        tip.style.top = '-6px';
    };
    el.querySelectorAll('.barra').forEach((g) => {
        g.addEventListener('mouseenter', () => mostrar(g));
        g.addEventListener('click', () => mostrar(g));
    });
    el.querySelector('svg').addEventListener('mouseleave', () => {
        tip.classList.add('hidden');
        el.querySelectorAll('.barra path').forEach((p) => p.setAttribute('fill', '#3b82f6'));
    });
}

function renderConsumo() {
    const r = consumoDados;
    $('consumo-periodos').innerHTML = [7, 30, 90].map((n) =>
        chipToggle(consumoDias === n, `data-periodo="${n}"`, `${n} dias`)).join('');
    const semTarifa = !r.tarifa_kwh;
    const tile = (rotulo, valor, detalhe = '') => `<div class="bg-gray-900/60 border border-gray-700/60 rounded-lg px-3 py-2">
        <div class="text-xs text-gray-500">${rotulo}</div>
        <div class="text-lg font-semibold tabular-nums text-gray-100">${valor}</div>
        ${detalhe ? `<div class="text-xs text-gray-500">${detalhe}</div>` : ''}</div>`;
    $('consumo-tiles').innerHTML =
        tile('Total no período', `${num(r.total_kwh, r.total_kwh < 1 ? 3 : 2)} kWh`, `${r.dias.length} dia${r.dias.length === 1 ? '' : 's'} com dados`) +
        tile('Custo no período', semTarifa ? '—' : brl(r.total_custo), semTarifa ? 'defina a tarifa abaixo' : `${brl(r.tarifa_kwh)} / kWh`) +
        (r.media_so_parcial
            ? tile('Média por dia', '—', 'disponível depois de 1 dia completo') +
              tile('Projeção 30 dias', '—', 'disponível depois de 1 dia completo')
            : tile('Média por dia', `${num(r.media_kwh, 2)} kWh`, 'só dias completos') +
              tile('Projeção 30 dias', semTarifa ? `${num(r.projecao_30_kwh, 0)} kWh` : brl(r.projecao_30_custo),
                  semTarifa ? 'pela média por dia' : `${num(r.projecao_30_kwh, 0)} kWh pela média`));
    desenharGrafico(r);
    $('consumo-tabela').innerHTML = r.dias.length ? `<table class="w-full text-sm tabular-nums">
        <thead><tr class="text-xs text-gray-500"><th class="text-left font-normal py-1">Dia</th><th class="text-right font-normal">kWh</th><th class="text-right font-normal">Custo</th></tr></thead>
        <tbody>${[...r.dias].reverse().map((d) => `<tr class="border-t border-gray-700/60">
            <td class="py-1 text-gray-300">${diaCurto(d.dia)}${d.parcial ? ' <span class="text-gray-500">(hoje)</span>' : ''}</td>
            <td class="text-right">${num(d.kwh, 3)}</td><td class="text-right">${semTarifa ? '—' : brl(d.custo)}</td></tr>`).join('')}</tbody>
        </table>` : '<p class="text-gray-500">Sem dados.</p>';
}

async function carregarConsumo() {
    try {
        consumoDados = await api('GET', `/api/consumo/${encodeURIComponent(consumoDev)}?dias=${consumoDias}`);
        renderConsumo();
    } catch (e) {
        toast(e.message, false);
    }
}

async function abrirConsumo(id) {
    const d = dispositivos.find((x) => x.id === id);
    consumoDev = id;
    $('consumo-titulo').textContent = `Consumo · ${d ? d.nome : ''}`;
    $('consumo-tooltip').classList.add('hidden');
    try {
        const cfg = await api('GET', '/api/config');
        $('form-tarifa').tarifa.value = cfg.tarifa_kwh ? String(cfg.tarifa_kwh).replace('.', ',') : '';
    } catch (e) { /* segue sem a tarifa no campo */ }
    $('modal-consumo').classList.remove('hidden');
    carregarConsumo();
}

$('consumo-periodos').addEventListener('click', (ev) => {
    const b = ev.target.closest('[data-periodo]');
    if (!b) return;
    consumoDias = Number(b.dataset.periodo);
    carregarConsumo();
});
$('form-tarifa').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    try {
        const r = await api('PUT', '/api/config', { tarifa_kwh: ev.target.tarifa.value.trim() || 0 });
        ev.target.tarifa.value = r.tarifa_kwh ? String(r.tarifa_kwh).replace('.', ',') : '';
        toast(r.tarifa_kwh ? `Tarifa salva: ${brl(r.tarifa_kwh)} por kWh` : 'Tarifa apagada');
        carregarConsumo();
    } catch (e) {
        toast(e.message, false);
    }
});
$('consumo-fechar').addEventListener('click', () => $('modal-consumo').classList.add('hidden'));
let redesenho = null;
window.addEventListener('resize', () => {
    if ($('modal-consumo').classList.contains('hidden') || !consumoDados) return;
    clearTimeout(redesenho);
    redesenho = setTimeout(() => desenharGrafico(consumoDados), 150);
});
$('modal-consumo').addEventListener('click', (e) => { if (e.target.id === 'modal-consumo') $('modal-consumo').classList.add('hidden'); });
document.addEventListener('keydown', (e) => { if (e.key === 'Escape') $('modal-consumo').classList.add('hidden'); });

// ---------- Atalhos ----------
const ICONES = ['💡', '🌙', '☀️', '✨', '🔌', '🏠', '🛋️', '🛏️', '🍽️', '🎬', '🚪', '⚡'];
const ACOES_ATALHO = {
    ligar: { nome: 'Ligar', dica: 'Liga todos os botões do grupo.' },
    desligar: { nome: 'Desligar', dica: 'Desliga todos os botões do grupo.' },
    alternar: { nome: 'Alternar', dica: 'Se algum estiver ligado, desliga todos; se estiver tudo desligado, liga todos.' },
};
let atalhos = [];
const executando = new Set();

function nomeBotao(chave) {
    const [devId, dp] = chave.split('|');
    return nomeAlvo(devId, dp);
}

function chipAtalho(a) {
    const rodando = executando.has(a.id);
    const cor = a.acao === 'ligar' ? 'hover:border-amber-400 hover:text-amber-200'
        : a.acao === 'desligar' ? 'hover:border-blue-500 hover:text-blue-300'
            : 'hover:border-emerald-500 hover:text-emerald-300';
    const dica = `${ACOES_ATALHO[a.acao].nome} ${a.alvos.length} botão(ões):\n${a.alvos.map(nomeBotao).join('\n')}`;
    return `<div class="inline-flex items-stretch rounded-xl border border-gray-700 bg-gray-800/80 overflow-hidden ${rodando ? 'pulsar' : ''}">
        <button data-executar="${esc(a.id)}" ${rodando ? 'disabled' : ''} title="${esc(dica)}"
            class="flex items-center gap-2 pl-3 pr-2 py-2 text-sm font-semibold text-gray-200 border border-transparent transition ${cor}">
            <span class="text-base leading-none">${esc(a.icone || '⚡')}</span><span class="whitespace-nowrap">${esc(a.nome)}</span>
        </button>
        <button data-editar-atalho="${esc(a.id)}" title="Editar atalho" class="px-2 text-xs text-gray-500 hover:text-blue-400 border-l border-gray-700">✎</button>
    </div>`;
}

function renderAtalhos() {
    $('atalhos').innerHTML = atalhos.map(chipAtalho).join('') +
        `<button id="btn-novo-atalho" class="text-sm px-3 py-2 rounded-xl border border-dashed border-gray-600 text-gray-400 hover:border-blue-500 hover:text-blue-400 transition whitespace-nowrap">+ Atalho</button>`;
}

async function carregarAtalhos() {
    try {
        atalhos = (await api('GET', '/api/atalhos')).atalhos;
        renderAtalhos();
    } catch (e) {
        aviso(`Não deu para carregar os atalhos: ${e.message}`);
    }
}

function tomadasQueDesliga(a) {
    // nomes das tomadas que o atalho vai desligar (alternar desliga se houver algo ligado no grupo)
    const ligadoAgora = (k) => {
        const [devId, dp] = k.split('|');
        const d = dispositivos.find((x) => x.id === devId);
        return !!(d && d.estado && d.estado.canais && d.estado.canais[dp] === true);
    };
    const vaiDesligar = a.acao === 'desligar' || (a.acao === 'alternar' && a.alvos.some(ligadoAgora));
    if (!vaiDesligar) return [];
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
    if (tomadas.length && !confirm(`"${a.nome}" vai desligar ${tomadas.length === 1 ? 'esta tomada' : 'estas tomadas'}:\n\n• ${tomadas.join('\n• ')}\n\nTudo o que estiver ligado nelas vai ficar sem energia. Continuar?`)) return;
    executando.add(id);
    renderAtalhos();
    try {
        const r = await api('POST', `/api/atalhos/${id}/executar`);
        const verbo = r.acao === 'ligar' ? 'ligado' : 'desligado';
        if (!r.falhas.length) {
            toast(`${a.nome}: ${r.ok} ${verbo}${r.ok === 1 ? '' : 's'}`);
        } else {
            const fora = [...new Set(r.falhas.map((f) => nomeBotao(f.botao).split(' · ')[0]))].join(', ');
            toast(`${a.nome}: ${r.ok} de ${r.alvos}. Fora do ar: ${fora}`, false);
        }
    } catch (e) {
        toast(`${a.nome}: ${e.message}`, false);
    }
    executando.delete(id);
    renderAtalhos();
    carregarDispositivos();
}

$('atalhos').addEventListener('click', (ev) => {
    const ex = ev.target.closest('[data-executar]');
    if (ex) return executarAtalho(ex.dataset.executar);
    const ed = ev.target.closest('[data-editar-atalho]');
    if (ed) return abrirAtalho(atalhos.find((x) => x.id === ed.dataset.editarAtalho));
    if (ev.target.closest('#btn-novo-atalho')) abrirAtalho(null);
});

// editor
let editandoAtalho = null;
let rascunho = null;

const chipToggle = (ativo, attrs, conteudo) =>
    `<button type="button" ${attrs} class="text-xs font-semibold px-2.5 py-1.5 rounded-lg border transition ${ativo
        ? 'border-blue-500 bg-blue-600/30 text-blue-200' : 'border-gray-700 bg-gray-900 text-gray-400 hover:border-gray-500'}">${conteudo}</button>`;

function candidatos() {
    // botões que a regra pega antes do "exceto"
    const tiposSel = new Set(rascunho.tipos);
    const devsSel = new Set(rascunho.dispositivos);
    return dispositivos.flatMap((d) => d.canais
        .filter((c) => (!tiposSel.size || tiposSel.has(c.tipo)) && (!devsSel.size || devsSel.has(d.id)))
        .map((c) => `${d.id}|${c.dp}`));
}

function renderEditorAtalho() {
    const r = rascunho;
    $('atalho-icones').innerHTML = ICONES.map((i) =>
        `<button type="button" data-icone="${i}" class="w-8 h-8 rounded-lg border text-base ${r.icone === i
            ? 'border-blue-500 bg-blue-600/30' : 'border-gray-700 bg-gray-900 hover:border-gray-500'}">${i}</button>`).join('');
    $('atalho-acoes').innerHTML = Object.entries(ACOES_ATALHO).map(([k, v]) => chipToggle(r.acao === k, `data-acao-atalho="${k}"`, v.nome)).join('');
    $('atalho-acao-dica').textContent = ACOES_ATALHO[r.acao].dica;
    $('atalho-modos').innerHTML = chipToggle(r.modo === 'regra', 'data-modo="regra"', '⚙ Por regra') +
        chipToggle(r.modo === 'selecao', 'data-modo="selecao"', '☑ Escolher um por um');
    $('atalho-filtros').classList.toggle('hidden', r.modo !== 'regra');
    $('atalho-tipos').innerHTML = tipos.map((t) =>
        chipToggle(r.tipos.includes(t), `data-tipo="${esc(t)}"`, `${infoTipo(t).icone} ${esc(infoTipo(t).nome)}`)).join('');
    $('atalho-comodos').innerHTML = dispositivos.map((d) =>
        chipToggle(r.dispositivos.includes(d.id), `data-comodo="${esc(d.id)}"`, esc(d.nome))).join('');

    // lista de botões: na regra, os candidatos (desmarcar = "exceto"); na seleção, todos
    const lista = r.modo === 'regra' ? candidatos() : dispositivos.flatMap((d) => d.canais.map((c) => `${d.id}|${c.dp}`));
    const marcado = (k) => (r.modo === 'regra' ? !r.exceto.includes(k) : r.botoes.includes(k));
    const nMarcados = lista.filter(marcado).length;
    $('atalho-lista-titulo').textContent = r.modo === 'regra' ? 'Botões que a regra pega (desmarque para deixar de fora)' : 'Escolha os botões';
    $('atalho-contagem').textContent = `${nMarcados} de ${lista.length}`;
    $('atalho-botoes').innerHTML = lista.length ? lista.map((k) => {
        const [devId, dp] = k.split('|');
        const d = dispositivos.find((x) => x.id === devId);
        const c = d && d.canais.find((x) => x.dp === dp);
        return `<label class="flex items-center gap-3 px-3 py-2 text-sm cursor-pointer hover:bg-gray-800">
            <input type="checkbox" data-botao="${esc(k)}" ${marcado(k) ? 'checked' : ''} class="accent-blue-500">
            <span class="w-5 text-center">${c ? infoTipo(c.tipo).icone : ''}</span>
            <span class="flex-1 truncate">${esc(nomeBotao(k))}</span>
        </label>`;
    }).join('') : '<p class="px-3 py-3 text-sm text-gray-500">Nenhum botão com esses filtros.</p>';
}

function abrirAtalho(a) {
    if (!dispositivos.length) return toast('Nenhum dispositivo ainda. Sincronize a nuvem primeiro.', false);
    editandoAtalho = a;
    rascunho = a
        ? { icone: a.icone || '⚡', acao: a.acao, modo: a.modo, tipos: [...a.tipos], dispositivos: [...a.dispositivos], exceto: [...a.exceto], botoes: [...a.botoes] }
        : { icone: '💡', acao: 'ligar', modo: 'regra', tipos: [], dispositivos: [], exceto: [], botoes: [] };
    const f = $('form-atalho');
    f.nome.value = a ? a.nome : '';
    $('atalho-titulo').textContent = a ? 'Editar atalho' : 'Novo atalho';
    $('atalho-apagar').classList.toggle('hidden', !a);
    renderEditorAtalho();
    $('modal-atalho').classList.remove('hidden');
    f.nome.focus();
}

const alternarItem = (lista, item) => (lista.includes(item) ? lista.filter((x) => x !== item) : [...lista, item]);

$('form-atalho').addEventListener('click', (ev) => {
    const b = ev.target.closest('button[type=button]');
    if (!b) return;
    if (b.dataset.icone) rascunho.icone = b.dataset.icone;
    else if (b.dataset.acaoAtalho) rascunho.acao = b.dataset.acaoAtalho;
    else if (b.dataset.modo) rascunho.modo = b.dataset.modo;
    else if (b.dataset.tipo) rascunho.tipos = alternarItem(rascunho.tipos, b.dataset.tipo);
    else if (b.dataset.comodo) rascunho.dispositivos = alternarItem(rascunho.dispositivos, b.dataset.comodo);
    else return;
    renderEditorAtalho();
});

$('atalho-botoes').addEventListener('change', (ev) => {
    const k = ev.target.dataset.botao;
    if (!k) return;
    if (rascunho.modo === 'regra') rascunho.exceto = ev.target.checked ? rascunho.exceto.filter((x) => x !== k) : [...rascunho.exceto, k];
    else rascunho.botoes = ev.target.checked ? [...rascunho.botoes, k] : rascunho.botoes.filter((x) => x !== k);
    renderEditorAtalho();
});

$('form-atalho').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const corpo = { ...rascunho, nome: ev.target.nome.value };
    try {
        if (editandoAtalho) await api('PUT', `/api/atalhos/${editandoAtalho.id}`, corpo);
        else await api('POST', '/api/atalhos', corpo);
        $('modal-atalho').classList.add('hidden');
        toast(editandoAtalho ? 'Atalho salvo' : 'Atalho criado');
        carregarAtalhos();
    } catch (e) {
        toast(e.message, false);
    }
});

$('atalho-cancelar').addEventListener('click', () => $('modal-atalho').classList.add('hidden'));
$('atalho-apagar').addEventListener('click', async () => {
    if (!editandoAtalho || !confirm(`Apagar o atalho "${editandoAtalho.nome}"?`)) return;
    try {
        await api('DELETE', `/api/atalhos/${editandoAtalho.id}`);
        $('modal-atalho').classList.add('hidden');
        toast('Atalho apagado');
        carregarAtalhos();
    } catch (e) {
        toast(e.message, false);
    }
});
document.addEventListener('keydown', (e) => { if (e.key === 'Escape') $('modal-atalho').classList.add('hidden'); });
$('modal-atalho').addEventListener('click', (e) => { if (e.target.id === 'modal-atalho') $('modal-atalho').classList.add('hidden'); });

abrirAba(location.hash.slice(1));
relogio();
setInterval(relogio, 1000);
carregarDispositivos().then(() => { carregarRotinas(); carregarAtalhos(); });
setInterval(() => { if (!document.hidden && !ocupados.size) carregarDispositivos(); }, 10000);
