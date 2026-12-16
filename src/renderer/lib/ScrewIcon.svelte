<script>
    // A screw at 45°, drawn on Lucide's 24-unit grid so it sits with the other tab icons.
    // Lucide's own screw loses its thread lines at tab size.
    let { size = 24, color = "currentColor", strokeWidth = 2, ...rest } = $props();
</script>

<svg xmlns="http://www.w3.org/2000/svg" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke={color} stroke-width={strokeWidth} stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" {...rest}>
    <g transform="translate(-1.94 1.94) rotate(45 12 12)">
        <rect x="7" y="1" width="10" height="5" rx="1.2" />
        <path d="M9.5 6v12.5l2.5 4 2.5-4V6" />
        <path d="M9.5 11.5l5-2.2" />
        <path d="M9.5 16l5-2.2" />
    </g>
</svg>
