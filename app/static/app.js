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
    const b = ev.target.closest('button.canal');
    if (!b || b.disabled) return;
    const d = dispositivos.find((x) => x.id === b.dataset.dev);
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
        await api('PATCH', `/api/dispositivos/${renomeando.id}`, { nome: ev.target.nome.value, canais });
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

abrirAba(location.hash.slice(1));
relogio();
setInterval(relogio, 1000);
carregarDispositivos().then(carregarRotinas);
setInterval(() => { if (!document.hidden && !ocupados.size) carregarDispositivos(); }, 10000);
