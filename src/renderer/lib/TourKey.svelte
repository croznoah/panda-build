<script>
    import Logo from "./Logo.svelte";
</script>

<svg viewBox="0 0 440 260" aria-hidden="true">
    <defs>
        <linearGradient id="key-metal" x2="0" y2="1">
            <stop stop-color="#94a9bf"/>
            <stop offset=".09" stop-color="#f9fcff"/>
            <stop offset=".46" stop-color="#c7d7e5"/>
            <stop offset="1" stop-color="#90a6bc"/>
        </linearGradient>
        <linearGradient id="key-edge">
            <stop stop-color="#3d5874"/>
            <stop offset=".64" stop-color="#7892ac"/>
            <stop offset=".7" stop-color="#415871"/>
            <stop offset="1" stop-color="#617e99"/>
        </linearGradient>
        <linearGradient id="key-orange" x2=".8" y2="1">
            <stop stop-color="#ffac54"/>
            <stop offset=".48" stop-color="#ff761e"/>
            <stop offset="1" stop-color="#ef5006"/>
        </linearGradient>
        <linearGradient id="key-rim">
            <stop stop-color="#b63709"/>
            <stop offset=".18" stop-color="#e35409"/>
            <stop offset=".8" stop-color="#bf3706"/>
            <stop offset=".92" stop-color="#902d10"/>
        </linearGradient>
        <path id="blade" d="M28 -29H226L250 -5V4L228 26H212L201 13H190L177 26H165L155 17H142L130 29H98V39H28Z"/>
        <rect id="bow" x="-75" y="-75" width="150" height="150" rx="36"/>
        <filter id="key-shadow" x="-50%" y="-80%" width="200%" height="260%">
            <feGaussianBlur stdDeviation="10"/>
        </filter>
    </defs>
    <g stroke="#6992b9" fill="none" opacity=".5" stroke-dasharray="4 5">
        <circle cx="129" cy="165" r="100"/>
        <path d="M0 216L440 40M129 34V260M356 0V136"/>
    </g>
    <g transform="translate(129 155)">
        <g transform="translate(0 27) matrix(.91 -.36 .42 .74 0 0)" filter="url(#key-shadow)" fill="#1a375a" opacity=".32">
            <use href="#blade"/><use href="#bow"/>
        </g>
        {#each Array(15) as _, i}
            <g transform="translate(0 {16-i}) matrix(.91 -.36 .42 .74 0 0)">
                <use href="#blade" fill="url(#key-edge)"/>
                <use href="#bow" fill="url(#key-rim)"/>
            </g>
        {/each}
        <g transform="matrix(.91 -.36 .42 .74 0 0)">
            <use href="#blade" fill="url(#key-metal)" stroke="#f6fbff" stroke-width="1.6"/>
            <path d="M72 -13H221L233 -1H72Z" fill="#698299"/>
            <path d="M72 -9H225L233 -1H72Z" fill="#a3bacf"/>
            <path d="M72 0H233" stroke="white" stroke-width="2"/>
            <use href="#bow" fill="url(#key-orange)" stroke="#ffb26c" stroke-width="2"/>
            <rect x="-58" y="-36" width="10" height="72" rx="5" fill="#ab3509" stroke="#ffab67" stroke-width="2"/>
            <g transform="translate(-34 -44)"><Logo size={88} /></g>
        </g>
    </g>
</svg>

<style>
    svg { width:100%; position:absolute; inset:0; height:100%; }
</style>
