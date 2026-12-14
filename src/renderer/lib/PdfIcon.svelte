<script>
    // File icon for PDFs: a red page with a folded corner and a PDF label.
    let { size = 13 } = $props();
</script>

<svg width={size} height={size} viewBox="0 0 16 16" aria-hidden="true" class="pdf-icon">
    <path d="M3.5 1h6.2L13 4.3V14a1 1 0 0 1-1 1H3.5a1 1 0 0 1-1-1V2a1 1 0 0 1 1-1Z" fill="#e5322d" />
    <path d="M9.7 1v2.3a1 1 0 0 0 1 1H13Z" fill="#fff" fill-opacity="0.55" />
    <text x="7.75" y="12.4" text-anchor="middle" font-size="4.6" font-weight="800" fill="#fff" font-family="system-ui, sans-serif" letter-spacing="-0.1">PDF</text>
</svg>

<style>
    .pdf-icon {
        flex: none;
        display: block;
    }
</style>
