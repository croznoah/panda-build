<script>
    let { size = 28, radius = 112 } = $props();
</script>

<!-- The Panda mark: two eye patches and a nose on orange. -->
<svg width={size} height={size} viewBox="0 0 512 512" aria-hidden="true" class="logo">
    <rect width="512" height="512" rx={radius} fill="#FF6A14" />
    <rect x="16" y="88" width="193.145" height="193.145" fill="#fff" />
    <rect x="116.435" y="188.435" width="79.8333" height="79.8333" fill="#000" />
    <rect x="215.583" y="344.239" width="79.8333" height="79.8333" fill="#000" />
    <rect x="301.855" y="88" width="193.145" height="193.145" fill="#fff" />
    <rect x="402.291" y="188.435" width="79.8333" height="79.8333" fill="#000" />
</svg>

<style>
    .logo {
        flex: none;
        display: block;
    }
</style>
