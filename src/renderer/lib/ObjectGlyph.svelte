<script>
    // Placeholder for a design with no model yet: a simple isometric part drawing.
    let { size = 96, centered = false } = $props();
    // The drawing spans y=34…116. Center it at y=75 in compact icons.
</script>

<svg width={size} height={size} viewBox={centered ? "0 15 120 120" : "0 0 120 120"} fill="none" aria-hidden="true">
    <!-- base plate -->
    <path d="M60 64 L104 86 L60 108 L16 86 Z" fill="var(--glyph-top)" />
    <path d="M16 86 L60 108 L60 116 L16 94 Z" fill="var(--glyph-left)" />
    <path d="M60 108 L104 86 L104 94 L60 116 Z" fill="var(--glyph-right)" />
    <!-- post -->
    <path d="M44 42 L44 90 A16 8 0 0 0 76 90 L76 42 Z" fill="var(--glyph-left)" />
    <path d="M60 42 L76 42 L76 90 A16 8 0 0 1 60 98 Z" fill="var(--glyph-right)" />
    <ellipse cx="60" cy="42" rx="16" ry="8" fill="var(--glyph-top)" />
    <ellipse cx="60" cy="42" rx="7" ry="3.5" fill="var(--glyph-hole)" />
    <!-- screw holes -->
    <ellipse cx="34" cy="86" rx="5" ry="2.5" fill="var(--glyph-hole)" />
    <ellipse cx="86" cy="86" rx="5" ry="2.5" fill="var(--glyph-hole)" />
    <g stroke="var(--glyph-line)" stroke-width="1.4" stroke-linejoin="round">
        <path d="M60 64 L104 86 L60 108 L16 86 Z M16 86 L16 94 L60 116 L104 94 L104 86 M60 108 L60 116" />
        <path d="M44 42 L44 90 A16 8 0 0 0 76 90 L76 42" />
        <ellipse cx="60" cy="42" rx="16" ry="8" />
    </g>
</svg>

<style>
    svg {
        --glyph-top: var(--surface);
        --glyph-left: var(--bg-3);
        --glyph-right: color-mix(in srgb, var(--bg-3) 70%, var(--muted));
        --glyph-hole: color-mix(in srgb, var(--bg-3) 50%, var(--muted));
        --glyph-line: color-mix(in srgb, var(--muted) 70%, transparent);
        display: block;
        filter: drop-shadow(0 6px 10px rgba(0, 0, 0, 0.06));
    }
</style>
