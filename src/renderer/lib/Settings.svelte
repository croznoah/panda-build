<script>
    import { onMount } from "svelte";
    import { X, ShieldCheck, ShieldAlert, Sun, Moon, Monitor, SlidersHorizontal, Cpu } from "@lucide/svelte";
    import Segmented from "./Segmented.svelte";
    import { ui, setTheme } from "./ui.svelte.js";

    let { info, onclose, onsaved } = $props();
    let s = $state(null);
    let key = $state("");
    let base = $state("");
    const originalTheme = ui.theme;
    let dialog;
    let saving = $state(false);
    let error = $state("");
    let closing = $state(false);

    onMount(() => {
        dialog.showModal();
        window.panda.settings.get().then((settings) => {
            s = settings;
            key = s.apiKey;
            base = s.apiBase || "";
        }).catch(() => (error = "Couldn’t load settings. Close and try again."));
    });

    function close(saved = false) {
        if (closing || (saving && !saved)) return;
        closing = true;
        if (!saved && ui.theme !== originalTheme) setTheme(originalTheme);
        setTimeout(() => {
            dialog.close();
            onclose();
        }, 160);
    }

    async function save(event) {
        event.preventDefault();
        if (!s || saving || closing) return;
        saving = true;
        error = "";
        try {
            await window.panda.settings.set({ budget: s.budget, followAgent: s.followAgent, apiKey: key.trim(), apiBase: base.trim() });
            onsaved(s.followAgent);
            close(true);
        } catch {
            saving = false;
            error = "Couldn’t save settings. Try again.";
        }
    }
</script>

<dialog bind:this={dialog} aria-labelledby="settings-title" closedby="any" class:closing
    oncancel={(event) => { event.preventDefault(); close(); }}>
    <form onsubmit={save}>
        <header>
            <h2 id="settings-title">Settings</h2>
            <button type="button" class="icon-btn" title="Close" onclick={() => close()}><X size={17} /></button>
        </header>
        {#if s}
            <div class="content">
                <section>
                    <h3><SlidersHorizontal size={16} /> Workspace</h3>
                    <div class="row">
                        <span>Appearance</span>
                        <Segmented size="sm" value={ui.theme} onchange={setTheme} options={[
                            { id: "light", label: "Light", icon: Sun },
                            { id: "dark", label: "Dark", icon: Moon },
                            { id: "system", label: "System", icon: Monitor },
                        ]} />
                    </div>
                    <label class="row">
                        <span>Follow the agent<small>Start each run following the agent’s work.</small></span>
                        <input type="checkbox" class="switch" role="switch" bind:checked={s.followAgent} />
                    </label>
                </section>
                <section>
                    <h3><Cpu size={16} /> Model access</h3>
                    <label>
                        API key or gateway token
                        <input class="field" type="password" autocomplete="off" bind:value={key} placeholder={s.envKey ? "Using the key from the environment" : "sk-or-… or your class token"} />
                    </label>
                    <label>
                        Gateway URL<small class="hint">Leave empty for OpenRouter. A class, club or lab can run an OpenAI-compatible gateway so members don’t need their own key.</small>
                        <input class="field" type="url" autocomplete="off" spellcheck="false" bind:value={base} placeholder={s.envBase || s.defaultBase} />
                    </label>
                    <label class="row">
                        <span>Spending limit per message<small>The agent pauses at this limit and asks to continue.</small></span>
                        <span class="amount">
                            <input aria-label="Spending limit per message in USD" class="field" type="number" required min="0.5" step="0.5" bind:value={s.budget} />
                            <span>USD</span>
                        </span>
                    </label>
                </section>
                <section class="sandbox">
                    <h3 class:ok={info?.sandbox && info?.sandboxInfo?.isolated !== false}>
                        {#if info?.sandbox && info?.sandboxInfo?.isolated === false}<ShieldAlert size={17} /> Runtime ready, not sandboxed{:else if info?.sandbox}<ShieldCheck size={17} /> Sandbox ready{:else}<ShieldAlert size={17} /> Sandbox unavailable{/if}
                    </h3>
                    {#if info?.sandbox}
                        <small>{info?.sandboxInfo?.note || "The terminal can write only to the current design folder and has no network access."}</small>
                    {:else}
                        <small>{info?.sandboxInfo?.problem || "The agent needs the sandbox to run terminal commands."}</small>
                    {/if}
                    <small class="selectable">Designs are saved in <code>{info?.root}</code></small>
                </section>
            </div>
        {/if}
        <footer>
            {#if error}<small role="alert">{error}</small>{/if}
            <button type="button" class="btn ghost" onclick={() => close()}>Cancel</button>
            <button class="btn primary" disabled={!s || saving}>{saving ? "Saving…" : "Save changes"}</button>
        </footer>
    </form>
</dialog>

<style>
    dialog {
        width: min(570px, 94vw);
        max-height: none;
        padding: 0;
        color: var(--text);
        background: var(--bg-1);
        border: 1px solid var(--line-2);
        border-radius: 24px;
        box-shadow: var(--shadow-lg);
        overflow: hidden;
        animation: enter 0.26s var(--ease);
    }
    dialog::backdrop {
        background: var(--scrim);
        backdrop-filter: blur(6px);
    }
    .closing {
        animation: exit 0.16s var(--ease) forwards;
    }
    @keyframes enter {
        from { opacity: 0; transform: scale(0.97) translateY(8px); }
    }
    @keyframes exit {
        to { opacity: 0; transform: scale(0.98); }
    }
    form {
        display: flex;
        flex-direction: column;
        max-height: calc(100vh - 40px);
        font-size: 13px;
    }
    header, footer, .row, h3 {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 8px;
    }
    header { padding: 14px 16px 10px 24px; }
    h2 {
        margin: 0;
        font-size: 20px;
        letter-spacing: -0.4px;
    }
    .content {
        overflow-y: auto;
        padding: 2px 16px 12px;
    }
    section {
        background: var(--surface);
        border: 1px solid var(--line);
        box-shadow: var(--shadow-sm);
        border-radius: 16px;
        padding: 15px 18px;
    }
    section + section { margin-top: 12px; }
    h3 {
        margin: 0;
        justify-content: flex-start;
        font-size: 14px;
        font-weight: 680;
    }
    label, .row {
        display: flex;
        font-weight: 590;
        margin-top: 12px;
    }
    label:not(.row) {
        flex-direction: column;
        gap: 5px;
    }
    label.row {
        padding-top: 12px;
        border-top: 1px solid var(--line);
    }
    label:has(.switch) { cursor: pointer; }
    small {
        display: block;
        font-size: 12px;
        color: var(--text-2);
        font-weight: 440;
        overflow-wrap: anywhere;
    }
    .field {
        height: 36px;
        padding-left: 12px;
        background-color: var(--bg-1);
        border-radius: 10px;
        font-weight: 480;
    }
    .amount {
        position: relative;
        width: 112px;
        flex: none;
    }
    .amount input { padding-right: 40px; }
    .amount span {
        position: absolute;
        right: 11px;
        top: 50%;
        transform: translateY(-50%);
        font-size: 11px;
        color: var(--text-2);
        pointer-events: none;
    }
    .switch {
        appearance: none;
        margin: 0;
        width: 36px;
        height: 22px;
        flex: none;
        border-radius: 999px;
        background: var(--bg-3);
        position: relative;
        cursor: pointer;
        transition: background 0.25s var(--ease);
    }
    .switch::after {
        content: "";
        position: absolute;
        top: 3px;
        left: 3px;
        width: 16px;
        height: 16px;
        border-radius: 50%;
        background: var(--surface);
        box-shadow: var(--shadow-sm);
        transition: transform 0.3s var(--spring);
    }
    .switch:checked {
        background: var(--accent);
    }
    .switch:checked::after {
        transform: translateX(14px);
        background: var(--on-accent);
    }
    .sandbox h3, [role="alert"] { color: var(--bad); }
    .sandbox h3.ok { color: var(--ok); }
    .sandbox small { margin-top: 5px; }
    code { font: 11px var(--mono); }
    footer {
        padding: 12px 18px;
        border-top: 1px solid var(--line);
        justify-content: flex-end;
    }
    footer small { margin-right: auto; }
    @media (max-height: 780px) {
        header { padding-block: 8px; }
        section { padding-block: 10px; }
        section + section, label, .row { margin-top: 8px; }
        label.row { padding-top: 8px; }
        footer { padding-block: 8px; }
    }
</style>
