<script>
    import { onMount, tick } from "svelte";
    import { X } from "@lucide/svelte";
    import { designTitle } from "../../design-title.js";

    // Rename a design. onsave(title) runs only when the name actually changes.
    let { title, onsave, onclose } = $props();
    let draft = $state(title);
    let dialog, input;
    let saving = $state(false);
    let error = $state("");
    let closing = $state(false);
    const next = $derived(designTitle(draft));
    const changed = $derived(!!next && next !== title);

    onMount(async () => {
        dialog.showModal();
        await tick();
        input.select();
    });

    function close() {
        if (closing || saving) return;
        closing = true;
        setTimeout(() => {
            dialog.close();
            onclose();
        }, 160);
    }

    async function save(event) {
        event.preventDefault();
        if (saving || closing) return;
        if (!changed) return close();
        saving = true;
        error = "";
        try {
            await onsave(next);
            saving = false;
            close();
        } catch {
            saving = false;
            error = "Couldn’t rename the design. Try again.";
        }
    }
</script>

<dialog bind:this={dialog} aria-labelledby="rename-title" closedby="any" class:closing
    oncancel={(event) => { event.preventDefault(); close(); }}>
    <form onsubmit={save}>
        <header>
            <h2 id="rename-title">Rename design</h2>
            <button type="button" class="icon-btn" title="Close" onclick={close}><X size={17} /></button>
        </header>
        <div class="content">
            <label>
                Name
                <input bind:this={input} class="field" bind:value={draft} maxlength="80" spellcheck="false" autocomplete="off" />
            </label>
        </div>
        <footer>
            {#if error}<small role="alert">{error}</small>{/if}
            <button type="button" class="btn ghost" onclick={close}>Cancel</button>
            <button class="btn primary" disabled={!next || saving}>{saving ? "Renaming…" : "Rename"}</button>
        </footer>
    </form>
</dialog>

<style>
    dialog {
        width: min(440px, 94vw);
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
        font-size: 13px;
    }
    header, footer {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 8px;
    }
    header { padding: 14px 16px 6px 24px; }
    h2 {
        margin: 0;
        font-size: 20px;
        letter-spacing: -0.4px;
    }
    .content { padding: 6px 24px 18px; }
    label {
        display: flex;
        flex-direction: column;
        gap: 6px;
        font-weight: 590;
    }
    .field {
        height: 40px;
        padding-left: 12px;
        background-color: var(--surface);
        border-radius: 10px;
        font-size: 14px;
        font-weight: 480;
        user-select: text;
    }
    footer {
        padding: 12px 18px;
        border-top: 1px solid var(--line);
        justify-content: flex-end;
    }
    footer small {
        margin-right: auto;
        font-size: 12px;
        color: var(--bad);
    }
</style>
