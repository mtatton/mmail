/* Native console glyph AND color acceptance for actual BBS_ADS bodies. */
#include <sstream>

static std::wstring ansiGlyph(const std::string &hex)
{
    std::string bytes;
    for(size_t i=0;i+1<hex.size();i+=2)bytes+=char(strtoul(hex.substr(i,2).c_str(),0,16));
    return infolineUtf8(bytes);
}

static void ansiCells(const wchar_t *root,int number,int firstRow)
{
    wchar_t name[80];swprintf(name,80,L"/%d.cells",number);
    std::ifstream expected((std::wstring(root)+name).c_str());
    int columns,rows,truncated;expected>>columns>>rows>>truncated;
    check(bool(expected)&&!truncated,"Read complete BBS_ADS reference canvas");
    refreshOutput();
    CONSOLE_SCREEN_BUFFER_INFO info;GetConsoleScreenBufferInfo(outputHandle,&info);
    COORD size={info.dwSize.X,info.dwSize.Y},origin={0,0};
    SMALL_RECT rectangle={0,0,SHORT(size.X-1),SHORT(size.Y-1)};
    std::vector<CHAR_INFO> cells(size.X*size.Y);
    check(ReadConsoleOutputW(outputHandle,&cells[0],size,origin,&rectangle)!=0,"Read native ANSI glyph/color cells");
    static const int pc[8]={0,4,2,6,1,5,3,7};
    int y,x,fg,bg,flags;std::string hex;
    bool good=true;unsigned checked=0;
    while(expected>>y>>x>>fg>>bg>>flags>>hex) {
        if(y+firstRow>=size.Y-1 || x>=size.X)continue;
        std::wstring glyph=ansiGlyph(hex);
        if(glyph.empty())continue;
        WORD attr=WORD(pc[fg&7]+((fg>=8 || (flags&1))?8:0)+(pc[bg&7]+(bg>=8?8:0))*16);
        if(flags&8)attr=WORD((attr>>4)|((attr&15)<<4));
        const CHAR_INFO &cell=cells[(y+firstRow)*size.X+x];
        if((cell.Char.UnicodeChar!=glyph[0] && !((flags&4)&&cell.Char.UnicodeChar==L' ')) || (cell.Attributes&255)!=attr) {
            fprintf(report,"CELL: message=%d row=%d column=%d glyph=%04x expected=%04x color=%02x expected=%02x\n",
                    number,y,x,unsigned(cell.Char.UnicodeChar),unsigned(glyph[0]),unsigned(cell.Attributes&255),unsigned(attr));
            good=false;break;
        }
        ++checked;
    }
    fprintf(report,"CELLS: message=%d width=%d checked=%u\n",number,int(size.X),checked);
    check(good&&checked>0,"BBS_ADS painted glyphs and colors match the renderer canvas");
}

static std::wstring ansiFrame(const wchar_t *root,int number,bool unicode=false)
{
    std::wstring result=frame();
    refreshOutput();CONSOLE_SCREEN_BUFFER_INFO info;GetConsoleScreenBufferInfo(outputHandle,&info);
    int width=info.dwSize.X;
    wchar_t name[80];swprintf(name,80,unicode?L"/%d.utf8.cells":L"/%d.cells",number);
    std::ifstream input((std::wstring(root)+name).c_str());int columns,rows,truncated;
    input>>columns>>rows>>truncated;
    int y,x,fg,bg,flags;std::string hex;
    while(input>>y>>x>>fg>>bg>>flags>>hex) {
        size_t at=size_t((y+5)*width+x)*2;
        if((flags&4)&&x<width&&y+6<info.dwSize.Y-1&&at<result.size())result[at]=L' ';
    }
    return result;
}

static void ansiChecks(const wchar_t *root)
{
    key(L'\r',VK_RETURN);key(L'\r',VK_RETURN);
    check(waitText(L"Subj:"),"Open BBS_ADS normal conference reader");
    ConsoleSettings active;
    std::ifstream cases((std::wstring(root)+L"/cases.txt").c_str());int number;
    bool first=true;
    while(cases>>number) {
        if(!first)key(L'+');first=false;
        for(SHORT width=60;width<=120;width+=20) {
            check(resizeConsole(width),"Resize BBS_ADS viewport without reflowing art");
            if(number==38103) {
                check(screen().find(L"F4 ANSI:ON") == std::wstring::npos || screen().find(L"F4 ANSI:ON(none)") != std::wstring::npos,
                      "Plain BBS_ADS message stays ordinary text");continue;
            }
            check(waitText(L"F4 ANSI:ON"),"ANSI appears automatically in the normal reader");
            ansiCells(root,number,6);
            key(0,VK_F4);check(waitText(L"F4 ANSI:OFF"),"F4 selects plain text");
            std::wstring plain=frame();
            key(0,VK_F4);std::wstring rendered=ansiFrame(root,number);
            for(int cycle=0;cycle<(number==38102?20:2);++cycle) {
                staleGlyphs();key(0,VK_F4);check(frame()==plain,"F4 plain redraw preserves every glyph and color");
                key(0,VK_F4);check(ansiFrame(root,number)==rendered,"F4 ANSI redraw restores every glyph and color (blink phase normalized)");
            }
            if(width==60) {
                for(int i=0;i<20;++i)key(L']');
                for(int i=0;i<20;++i)key(L'[');
                check(ansiFrame(root,number)==rendered,"Horizontal pan returns to the intact original canvas");
            }
            key(21,'U',LEFT_CTRL_PRESSED);std::wstring unicode=ansiFrame(root,number,true);
            for(int i=0;i<(number==38102?20:2);++i) {
                key(21,'U',LEFT_CTRL_PRESSED);check(ansiFrame(root,number)==rendered,"UTF-8 off restores legacy ANSI cells");
                key(21,'U',LEFT_CTRL_PRESSED);check(ansiFrame(root,number,true)==unicode,"UTF-8 on restores Unicode ANSI cells");
            }
            key(21,'U',LEFT_CTRL_PRESSED);
            key(L'v','V');check(waitText(L"ANSI View"),"Open dedicated ANSI viewer");
            ansiCells(root,number,1);key(L'q','Q');
        }
    }
    check(ConsoleSettings().modesEqual(active),"BBS_ADS viewing leaves console modes and code pages intact");
    key(24,'X',LEFT_CTRL_PRESSED);
}
