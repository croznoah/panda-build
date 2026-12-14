<script module>
    const cache = new Map();
    export function loadImage(projectId, rel) {
        const key = projectId + "/" + rel;
        if (!cache.has(key))
            cache.set(
                key,
                window.panda.files
                    .read(projectId, rel)
                    .then((r) => r.data)
                    .catch(() => null),
            );
        return cache.get(key);
    }
</script>

<script>
    import { ui } from "./ui.svelte.js";
    let { projectId, rel, alt = "", class: klass = "" } = $props();
    let src = $state(null);
    $effect(() => {
        loadImage(projectId, rel).then((d) => (src = d));
    });
</script>

{#if src}
    <button class="pimg {klass}" onclick={() => (ui.lightbox = src)} title="Open image">
        <img {src} {alt} loading="lazy" />
    </button>
{:else}
    <div class="pimg {klass} ph"></div>
{/if}

<style>
    .pimg {
        display: block;
        border-radius: 10px;
        overflow: hidden;
        border: 1px solid var(--line-2);
        background: #fff;
        cursor: zoom-in;
    }
    .pimg img {
        display: block;
        width: 100%;
        height: 100%;
        object-fit: contain;
    }
    .ph {
        background: var(--bg-3);
        animation: pulse 1.4s infinite;
    }
</style>
