# MOD GUI menu test

Runs `modgui/asr10.js` the way mod-ui does - a jQuery icon element and a
`(event, funcs)` call with the same event shapes - and checks the menus are the
ones the X11 GUI draws and that each item sends what the plug-in expects.

    cd lv2/test
    npm install jsdom jquery
    node modgui_menu_test.js

It needs no ASR-10 ROMs and no device: the plug-in's replies are fed in as the
patch properties it would send.
