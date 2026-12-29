# Liquid Glass

Adapted from [kucukkanat/liquid-glass](https://github.com/kucukkanat/liquid-glass/tree/main/packages/glass/src) v0.1.0. [MIT license](../../public/liquid-glass.LICENSE.txt) © 2026 kucukkanat. Vite copies this notice into the offline web bundle.

FL Transfer uses the Glass primitive and surface CSS. The rounded-box displacement and RGB separation are evaluated in one shared WebGL 2 wallpaper layer. WebView2 and WKWebView apply the frost with native CSS blur. The canvas only redraws on layout changes and scrolling, using cached card positions. Devices without accelerated WebGL use the CSS surface alone.
