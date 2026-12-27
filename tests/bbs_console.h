/* Opt-in real bbs scenarios, included by the native console driver. */
static std::string bbsCase;
static unsigned bbsFailures = 0, bbsSerial = 0;
static SHORT bbsWidth = 100, bbsHeight = 25;
static std::wstring bbsRoot;

static std::wstring bbsUtf8(const std::string &text)
{
    int count = MultiByteToWideChar(CP_UTF8,0,text.data(),int(text.size()),0,0);
    std::wstring result(count,L' ');
    if (count) MultiByteToWideChar(CP_UTF8,0,text.data(),int(text.size()),&result[0],count);
    return result;
}

static void bbsSnapshot(const char *label)
{
    wchar_t name[128]; swprintf(name,128,L"/%04u-%hs.utf16",++bbsSerial,label);
    FILE *file = _wfopen((bbsRoot+name).c_str(),L"wb");
    std::wstring text = screen();
    if (file) { fwrite(text.data(),sizeof(wchar_t),text.size(),file); fclose(file); }
    swprintf(name,128,L"/%04u-%hs.cells",bbsSerial,label);
    file = _wfopen((bbsRoot+name).c_str(),L"wb");
    text = frame();
    if (file) { fwrite(text.data(),sizeof(wchar_t),text.size(),file); fclose(file); }
}

static void bbsExpect(bool passed,const char *label,int number=0)
{
    fprintf(report,"%s: %s message=%d\n",passed?"PASS":"FAIL",label,number); fflush(report);
    if (!passed) { ++bbsFailures; bbsSnapshot("failure"); }
}

static void bbsConfigure(const wchar_t *root)
{
    bbsRoot=root;
    std::ifstream input((bbsRoot+L"/scenario.txt").c_str());
    int width,height; input >> bbsCase >> width >> height;
    check(bool(input),"Read real-packet scenario configuration");
    bbsWidth=SHORT(width); bbsHeight=SHORT(height);
    check(resizeConsole(bbsWidth,false,bbsHeight),"Prepare native real-packet dimensions");
}

static void bbsOverview(bool reply=false)
{
    key(0,reply?VK_HOME:VK_END); key(L'\r',VK_RETURN);
    check(waitText(L"Msg#"),"Open real packet message overview");
}

static int bbsPosition(int number)
{
    for (int position=1;position<=116;++position) {
        wchar_t filename[80];swprintf(filename,80,L"/expected/%d.txt",position);
        std::ifstream input((bbsRoot+filename).c_str());int actual=0;input>>actual;
        if (actual==number) return position;
    }
    return number;
}

static void bbsMessage(int number=1)
{
    key(0,VK_HOME);
    int position=bbsPosition(number);
    for (int i=1;i<position;++i) key(0,VK_DOWN);
    key(L'\r',VK_RETURN);
    check(waitText(L"Subj:"),"Open real message reader");
}

static void bbsReader(int number)
{
    wchar_t filename[80]; swprintf(filename,80,L"/expected/%d.txt",number);
    std::ifstream input((bbsRoot+filename).c_str(),std::ios::binary);
    std::string line; getline(input,line);
    int actualNumber=atoi(line.c_str());
    wchar_t expected[100]; swprintf(expected,100,L" %d (%d of 116)",actualNumber,number);
    wchar_t identity[60];swprintf(identity,60,L" %d (",actualNumber);
    check(waitText(identity),"Reader reached the expected real message before assertions");
    const char *labels[]={"Reader subject preserves QWKE metadata","Reader sender preserved","Reader recipient preserved"};
    std::wstring contents=screen();
    for (int field=0;field<3;++field) {
        getline(input,line);
        bbsExpect(contents.find(bbsUtf8(line))!=std::wstring::npos,labels[field],number);
    }
    getline(input,line);
    bbsExpect(contents.find(bbsUtf8(line))!=std::wstring::npos,"Reader body prefix",number);
    bbsExpect(contents.find(identity)!=std::wstring::npos,"Reader message identity",number);
    if (bbsWidth==60)
        bbsExpect(contents.find(expected)!=std::wstring::npos,"Narrow reader counter is not overwritten by Date",actualNumber);
}

static std::wstring bbsToggle()
{
    staleGlyphs(); key(21,'U',LEFT_CTRL_PRESSED);
    bbsExpect(screen().find(L"STALE_GLYPHS")==std::wstring::npos,"Encoding switch clears residual glyphs");
    return frame();
}

static void bbsCycles(int count=20)
{
    std::wstring unicode=frame(),legacy=bbsToggle();
    for (int cycle=0;cycle<count;++cycle) {
        bbsToggle(); bbsExpect(waitFrame(unicode),"UTF-8 glyphs/colors stable through cycle",cycle);
        bbsToggle(); bbsExpect(waitFrame(legacy),"Legacy glyphs/colors stable through cycle",cycle);
    }
    bbsToggle();
}

static void bbsAnsi()
{
    key(L'v','V'); check(waitText(L"ANSI View"),"Open real message ANSI viewer");
}

static void bbsChecks(const wchar_t *root)
{
    std::string config=readFile(bbsRoot+L"/mmail.rc"),packet=readFile(bbsRoot+L"/down/testbbs.qwk");
    std::string rep=readFile(bbsRoot+L"/up/bbs.rep");
    key(L'\r',VK_RETURN);
    check(waitText(L"View bulletins",30000),"Real-packet bulletin prompt follows reply import");
    key(L'n','N'); check(waitText(L"Area#"),"Real-packet conference list is ready");
    ConsoleSettings active;
    bool mutating=bbsCase=="reply-edit" || bbsCase=="reply-compose" || bbsCase=="reply-legacy";
    if (bbsCase=="startup-toggle") { key(0,VK_END);key(21,'U',LEFT_CTRL_PRESSED); }
    if (bbsCase=="traversal" || bbsCase=="indexed" || bbsCase=="startup-toggle") {
        bbsOverview(); bbsMessage();
        for (int number=1;number<=116;++number) {
            bbsReader(number); bbsSnapshot("reader");
            bbsAnsi(); bbsSnapshot("ansi"); key(L'q','Q');
            check(waitText(L"Subj:"),"ANSI viewer returns to reader");
            if (number<116) key(L'+',VK_ADD);
        }
        key(L'q','Q'); key(L'q','Q');
        key(0,VK_HOME);key(0,VK_DOWN);key(L'\r',VK_RETURN);
        bbsExpect(waitText(L"Msg#"),"Personal collection opens with actual replies loaded");
        key(L'q','Q');
    } else if (bbsCase=="fresh-legacy") {
        bbsOverview();bbsMessage(102);
        for (int view=0;view<2;++view) {
            if (view) bbsAnsi();
            std::wstring legacy=frame(),unicode;
            bbsSnapshot(view?"fresh-legacy-ansi":"fresh-legacy-reader");
            for (int cycle=0;cycle<20;++cycle) {
                bbsToggle();if (!cycle) unicode=frame();
                bbsExpect(waitFrame(unicode),"UTF-8 frame agrees across switches from fresh legacy",cycle);
                bbsToggle();
                bbsExpect(waitFrame(legacy),"Return matches fresh legacy glyphs and colors",cycle);
            }
            if (view) key(L'q');
        }
        key(L'q');key(L'q');
    } else if (bbsCase=="unicode-pages" || bbsCase=="unicode-coffee") {
        bbsOverview();
        const int numbers[]={2,4,12,101,102,103};
        for (unsigned index=0;index<sizeof numbers/sizeof *numbers;++index) {
            int number=numbers[index];
            if (bbsCase=="unicode-coffee" && number!=12) continue;
            bbsMessage(number);
            wchar_t filename[80];swprintf(filename,80,L"/expected/%d.unicode",number);
            std::ifstream input((bbsRoot+filename).c_str(),std::ios::binary);
            std::vector<std::wstring> glyphs;std::string line;
            while (getline(input,line)) glyphs.push_back(bbsUtf8(line));
            for (int view=0;view<2;++view) {
                if (view) bbsAnsi();
                key(0,VK_HOME);std::wstring previous,all;int pages=0;
                for (;pages<120;++pages) {
                    std::wstring current=frame();
                    if (pages && current==previous) break;
                    previous=current;all+=screen();bbsSnapshot(view?"ansi-page":"reader-page");
                    key(0,VK_NEXT);
                }
                bool preserved=true;
                for (size_t glyph=0;glyph<glyphs.size();++glyph)
                    if (all.find(glyphs[glyph])==std::wstring::npos) {
                        preserved=false;
                        fprintf(report,"MISSING: message=%d view=%d UTF16=%04x\n",number,view,unsigned(glyphs[glyph][0]));
                    }
                bbsExpect(preserved,view?"All body Unicode glyphs survive ANSI paging":"All body Unicode glyphs survive reader paging",number);
                bbsExpect(pages<120,"Page navigation reaches message end",number);
                if (view) key(L'q');
            }
            key(L'q');
        }
        key(L'q');
    } else if (bbsCase=="matrix") {
        key(0,VK_END);bbsCycles();
        key(L'\r',VK_RETURN);check(waitText(L"Msg#"),"Open matrix overview");
        bbsMessage(102);bbsReader(bbsPosition(102));key(L'q','Q');
        bbsCycles();std::wstring overview=frame();
        key(L'\r',VK_RETURN);check(waitText(L"Subj:"),"Reopen focused message 102");
        bbsCycles();bbsAnsi();bbsCycles();key(L'q','Q');key(L'q','Q');
        bbsExpect(waitFrame(overview),"Overview unchanged after reader/ANSI visits");
        key(L'q','Q');bbsOverview(true);bbsMessage();
        bbsExpect(screen().find(L"Dear Michiel")!=std::wstring::npos,"Actual queued reply body displayed");
        bbsCycles();bbsAnsi();bbsCycles();bbsSnapshot("reply-final");
        key(L'q','Q');key(L'q','Q');key(L'q','Q');
    } else if (bbsCase=="soak") {
        bbsOverview();bbsMessage(102);
        DWORD started=GetTickCount();
        for (int segment=0;segment<10;++segment) {
            if (segment%2) bbsAnsi();
            std::wstring unicode=frame(),legacy;
            for (int toggle=0;toggle<100;++toggle) {
                std::wstring actual=bbsToggle();
                if (!toggle) legacy=actual;
                bbsExpect(waitFrame(toggle%2?unicode:legacy),"Soak frame identity",segment*100+toggle);
            }
            if (segment%2) key(L'q','Q');
            PROCESS_MEMORY_COUNTERS memory={}; memory.cb=sizeof memory;
            if (GetProcessMemoryInfo(child.hProcess,&memory,sizeof memory))
                fprintf(report,"METRIC: rss_kib=%llu segment=%d\n",(unsigned long long)(memory.WorkingSetSize/1024),segment);
            check(resizeConsole(segment%2?100:120,true,segment%2?25:40),"Resize during endurance run");
        }
        fprintf(report,"METRIC: switches=1000 seconds=%.3f\n",(GetTickCount()-started)/1000.0);
        key(L'q','Q');key(L'q','Q');
    } else if (mutating) {
        if (bbsCase=="reply-legacy") {
            key(L'^','6');
            for (const wchar_t *p=L"FIDOTEST";*p;++p) key(*p);
            key(L'\r',VK_RETURN);key(0,VK_HOME);key(0,VK_DOWN);key(L'\r',VK_RETURN);
            check(waitText(L"Msg#"),"Open actual legacy conference");
        } else bbsOverview(bbsCase=="reply-edit");
        bbsMessage(bbsCase=="reply-compose"?103:1);
        std::string before=readFile(bbsRoot+L"/up/bbs.rep");
        key(bbsCase=="reply-edit"?L'e':L'r');
        for (int attempt=0;attempt<40;++attempt) {
            std::wstring view=screen();
            if (readFile(bbsRoot+L"/up/bbs.rep")!=before &&
                ConsoleSettings().modesEqual(active) && view.find(L"Subj:")==view.rfind(L"Subj:")) break;
            if (view.find(L"Reply goes to area")!=std::wstring::npos || view.find(L"Make letter private")!=std::wstring::npos ||
                view.find(L"Subj:")!=view.rfind(L"Subj:")) key(L'\r',VK_RETURN);
            else Sleep(200);
        }
        bbsExpect(readFile(bbsRoot+L"/up/bbs.rep")!=before,"Editor actually saves a changed REP");
        bbsExpect(waitText(L"Subj:"),"Return from editing real-packet reply");
        bbsExpect(ConsoleSettings().modesEqual(active),"External editor console modes/code pages restored");
        bbsSnapshot("after-editor");
        key(L'q','Q');key(L'q','Q');
    } else if (bbsCase=="collections") {
        key(0,VK_HOME);key(0,VK_DOWN);key(L'\r',VK_RETURN);
        bbsExpect(waitText(L"by number (45)"),"Personal collection matches independent 45-message index");
        key(0,VK_END);key(L'\r',VK_RETURN);check(waitText(L"Subj:"),"Open personal message");
        bbsExpect(screen().find(L"Mikoláš")!=std::wstring::npos,"Personal collection preserves destination UTF-8 body");
        key(L'q');key(L'q');
        std::ifstream input((bbsRoot+L"/empty-conferences.txt").c_str(),std::ios::binary);
        std::string line;
        while (getline(input,line)) {
            std::wstring name=bbsUtf8(line);
            key(L'^');check(waitText(L"Filter on:"),"Empty-conference filter prompt");
            for (size_t i=0;i<name.size();++i) key(name[i]);
            key(L'\r',VK_RETURN);key(0,VK_HOME);key(0,VK_DOWN);key(L'\r',VK_RETURN);
            bbsExpect(screen().find(L"Area#")!=std::wstring::npos && screen().find(L"by number")==std::wstring::npos,"Empty conference stays in area list");
            bbsSnapshot("empty");key(L'^');key(L'\r',VK_RETURN);
        }
    } else if (bbsCase=="legacy") {
        std::ifstream input((bbsRoot+L"/legacy-conferences.txt").c_str(),std::ios::binary);
        std::string row;
        while (getline(input,row)) {
            size_t first=row.find('\t'),last=row.rfind('\t');
            int conference=atoi(row.substr(0,first).c_str());
            std::wstring name=bbsUtf8(row.substr(first+1,last-first-1));
            key(L'^');check(waitText(L"Filter on:"),"Legacy conference filter prompt");
            for (size_t i=0;i<name.size();++i) key(name[i]);
            key(L'\r',VK_RETURN);key(0,VK_HOME);key(0,VK_DOWN);key(L'\r',VK_RETURN);
            check(waitText(L"Msg#"),"Open populated legacy conference");
            key(0,VK_HOME);key(L'\r',VK_RETURN);check(waitText(L"Subj:"),"Open legacy message");
            bbsExpect(screen().substr(bbsWidth,bbsWidth).find(L"UTF-8")==std::wstring::npos,"Legacy conference keeps legacy mode",conference);
            bbsSnapshot("legacy");key(L'q');key(L'q');
            key(L'^');key(L'\r',VK_RETURN);
        }
    } else if (bbsCase.compare(0,6,"reload")==0) {
        bbsOverview(true);bbsMessage();
        if (bbsCase=="reload-edited" || bbsCase=="reload-composed" || bbsCase=="reload-legacy") {
            key(L'q');key(0,VK_END);key(L'\r',VK_RETURN);key(0,VK_END);
            bbsExpect(waitText(bbsCase=="reload-legacy"?L"Legacy café":L"Příliš žluťoulinkatý kůň úpěl ďábelské ódy."),"Generated REP reloads exact edited text");
        } else {
            bbsExpect(screen().find(L"Mikoláš")!=std::wstring::npos,"Existing REP Czech text reloads intact");
            bbsExpect(screen().find(L"Re: UTF-8 FidoNet - thank You for it")!=std::wstring::npos,"Existing REP complete subject reloads");
        }
        key(L'q','Q');key(L'q','Q');
    }
    bbsExpect(readFile(bbsRoot+L"/mmail.rc")==config,"Campaign leaves configuration unchanged");
    bbsExpect(readFile(bbsRoot+L"/down/testbbs.qwk")==packet,"Campaign leaves copied QWK unchanged");
    if (!mutating) bbsExpect(readFile(bbsRoot+L"/up/bbs.rep")==rep,"Read-only campaign preserves actual REP bytes");
    bbsExpect(ConsoleSettings().modesEqual(active),"Campaign preserves active terminal modes/code pages");
    key(L'q','Q');key(L'q','Q');
}
