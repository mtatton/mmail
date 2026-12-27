/* Opt-in real INFOLINE scenarios, included by the native console driver. */
static std::string infolineCase;
static unsigned infolineFailures = 0, infolineSerial = 0;
static SHORT infolineWidth = 100, infolineHeight = 25;
static std::wstring infolineRoot;

static std::wstring infolineUtf8(const std::string &text)
{
    int count = MultiByteToWideChar(CP_UTF8,0,text.data(),int(text.size()),0,0);
    std::wstring result(count,L' ');
    if (count) MultiByteToWideChar(CP_UTF8,0,text.data(),int(text.size()),&result[0],count);
    return result;
}

static void infolineSnapshot(const char *label)
{
    wchar_t name[128]; swprintf(name,128,L"/%04u-%hs.utf16",++infolineSerial,label);
    FILE *file = _wfopen((infolineRoot+name).c_str(),L"wb");
    std::wstring text = screen();
    if (file) { fwrite(text.data(),sizeof(wchar_t),text.size(),file); fclose(file); }
    swprintf(name,128,L"/%04u-%hs.cells",infolineSerial,label);
    file = _wfopen((infolineRoot+name).c_str(),L"wb");
    text = frame();
    if (file) { fwrite(text.data(),sizeof(wchar_t),text.size(),file); fclose(file); }
}

static void infolineExpect(bool passed,const char *label,int number=0)
{
    fprintf(report,"%s: %s message=%d\n",passed?"PASS":"FAIL",label,number); fflush(report);
    if (!passed) { ++infolineFailures; infolineSnapshot("failure"); }
}

static void infolineConfigure(const wchar_t *root)
{
    infolineRoot=root;
    std::ifstream input((infolineRoot+L"/scenario.txt").c_str());
    int width,height; input >> infolineCase >> width >> height;
    check(bool(input),"Read real-packet scenario configuration");
    infolineWidth=SHORT(width); infolineHeight=SHORT(height);
    check(resizeConsole(infolineWidth,false,infolineHeight),"Prepare native real-packet dimensions");
}

static void infolineOverview(bool reply=false)
{
    key(0,reply?VK_HOME:VK_END); key(L'\r',VK_RETURN);
    check(waitText(L"Msg#"),"Open real packet message overview");
}

static int infolinePosition(int number)
{
    for (int position=1;position<=116;++position) {
        wchar_t filename[80];swprintf(filename,80,L"/expected/%d.txt",position);
        std::ifstream input((infolineRoot+filename).c_str());int actual=0;input>>actual;
        if (actual==number) return position;
    }
    return number;
}

static void infolineMessage(int number=1)
{
    key(0,VK_HOME);
    int position=infolinePosition(number);
    for (int i=1;i<position;++i) key(0,VK_DOWN);
    key(L'\r',VK_RETURN);
    check(waitText(L"Subj:"),"Open real message reader");
}

static void infolineReader(int number)
{
    wchar_t filename[80]; swprintf(filename,80,L"/expected/%d.txt",number);
    std::ifstream input((infolineRoot+filename).c_str(),std::ios::binary);
    std::string line; getline(input,line);
    int actualNumber=atoi(line.c_str());
    wchar_t expected[100]; swprintf(expected,100,L" %d (%d of 116)",actualNumber,number);
    wchar_t identity[60];swprintf(identity,60,L" %d (",actualNumber);
    check(waitText(identity),"Reader reached the expected real message before assertions");
    const char *labels[]={"Reader subject preserves QWKE metadata","Reader sender preserved","Reader recipient preserved"};
    std::wstring contents=screen();
    for (int field=0;field<3;++field) {
        getline(input,line);
        infolineExpect(contents.find(infolineUtf8(line))!=std::wstring::npos,labels[field],number);
    }
    getline(input,line);
    infolineExpect(contents.find(infolineUtf8(line))!=std::wstring::npos,"Reader body prefix",number);
    infolineExpect(contents.find(identity)!=std::wstring::npos,"Reader message identity",number);
    if (infolineWidth==60)
        infolineExpect(contents.find(expected)!=std::wstring::npos,"Narrow reader counter is not overwritten by Date",actualNumber);
}

static std::wstring infolineToggle()
{
    staleGlyphs(); key(21,'U',LEFT_CTRL_PRESSED);
    infolineExpect(screen().find(L"STALE_GLYPHS")==std::wstring::npos,"Encoding switch clears residual glyphs");
    return frame();
}

static void infolineCycles(int count=20)
{
    std::wstring unicode=frame(),legacy=infolineToggle();
    for (int cycle=0;cycle<count;++cycle) {
        infolineToggle(); infolineExpect(waitFrame(unicode),"UTF-8 glyphs/colors stable through cycle",cycle);
        infolineToggle(); infolineExpect(waitFrame(legacy),"Legacy glyphs/colors stable through cycle",cycle);
    }
    infolineToggle();
}

static void infolineAnsi()
{
    key(L'v','V'); check(waitText(L"ANSI View"),"Open real message ANSI viewer");
}

static void infolineChecks(const wchar_t *root)
{
    std::string config=readFile(infolineRoot+L"/mmail.rc"),packet=readFile(infolineRoot+L"/down/testbbs.qwk");
    std::string rep=readFile(infolineRoot+L"/up/infoline.rep");
    key(L'\r',VK_RETURN);
    check(waitText(L"View bulletins",30000),"Real-packet bulletin prompt follows reply import");
    key(L'n','N'); check(waitText(L"Area#"),"Real-packet conference list is ready");
    ConsoleSettings active;
    bool mutating=infolineCase=="reply-edit" || infolineCase=="reply-compose" || infolineCase=="reply-legacy";
    if (infolineCase=="startup-toggle") { key(0,VK_END);key(21,'U',LEFT_CTRL_PRESSED); }
    if (infolineCase=="traversal" || infolineCase=="indexed" || infolineCase=="startup-toggle") {
        infolineOverview(); infolineMessage();
        for (int number=1;number<=116;++number) {
            infolineReader(number); infolineSnapshot("reader");
            infolineAnsi(); infolineSnapshot("ansi"); key(L'q','Q');
            check(waitText(L"Subj:"),"ANSI viewer returns to reader");
            if (number<116) key(L'+',VK_ADD);
        }
        key(L'q','Q'); key(L'q','Q');
        key(0,VK_HOME);key(0,VK_DOWN);key(L'\r',VK_RETURN);
        infolineExpect(waitText(L"Msg#"),"Personal collection opens with actual replies loaded");
        key(L'q','Q');
    } else if (infolineCase=="fresh-legacy") {
        infolineOverview();infolineMessage(102);
        for (int view=0;view<2;++view) {
            if (view) infolineAnsi();
            std::wstring legacy=frame(),unicode;
            infolineSnapshot(view?"fresh-legacy-ansi":"fresh-legacy-reader");
            for (int cycle=0;cycle<20;++cycle) {
                infolineToggle();if (!cycle) unicode=frame();
                infolineExpect(waitFrame(unicode),"UTF-8 frame agrees across switches from fresh legacy",cycle);
                infolineToggle();
                infolineExpect(waitFrame(legacy),"Return matches fresh legacy glyphs and colors",cycle);
            }
            if (view) key(L'q');
        }
        key(L'q');key(L'q');
    } else if (infolineCase=="unicode-pages" || infolineCase=="unicode-coffee") {
        infolineOverview();
        const int numbers[]={2,4,12,101,102,103};
        for (unsigned index=0;index<sizeof numbers/sizeof *numbers;++index) {
            int number=numbers[index];
            if (infolineCase=="unicode-coffee" && number!=12) continue;
            infolineMessage(number);
            wchar_t filename[80];swprintf(filename,80,L"/expected/%d.unicode",number);
            std::ifstream input((infolineRoot+filename).c_str(),std::ios::binary);
            std::vector<std::wstring> glyphs;std::string line;
            while (getline(input,line)) glyphs.push_back(infolineUtf8(line));
            for (int view=0;view<2;++view) {
                if (view) infolineAnsi();
                key(0,VK_HOME);std::wstring previous,all;int pages=0;
                for (;pages<120;++pages) {
                    std::wstring current=frame();
                    if (pages && current==previous) break;
                    previous=current;all+=screen();infolineSnapshot(view?"ansi-page":"reader-page");
                    key(0,VK_NEXT);
                }
                bool preserved=true;
                for (size_t glyph=0;glyph<glyphs.size();++glyph)
                    if (all.find(glyphs[glyph])==std::wstring::npos) {
                        preserved=false;
                        fprintf(report,"MISSING: message=%d view=%d UTF16=%04x\n",number,view,unsigned(glyphs[glyph][0]));
                    }
                infolineExpect(preserved,view?"All body Unicode glyphs survive ANSI paging":"All body Unicode glyphs survive reader paging",number);
                infolineExpect(pages<120,"Page navigation reaches message end",number);
                if (view) key(L'q');
            }
            key(L'q');
        }
        key(L'q');
    } else if (infolineCase=="matrix") {
        key(0,VK_END);infolineCycles();
        key(L'\r',VK_RETURN);check(waitText(L"Msg#"),"Open matrix overview");
        infolineMessage(102);infolineReader(infolinePosition(102));key(L'q','Q');
        infolineCycles();std::wstring overview=frame();
        key(L'\r',VK_RETURN);check(waitText(L"Subj:"),"Reopen focused message 102");
        infolineCycles();infolineAnsi();infolineCycles();key(L'q','Q');key(L'q','Q');
        infolineExpect(waitFrame(overview),"Overview unchanged after reader/ANSI visits");
        key(L'q','Q');infolineOverview(true);infolineMessage();
        infolineExpect(screen().find(L"Dear Michiel")!=std::wstring::npos,"Actual queued reply body displayed");
        infolineCycles();infolineAnsi();infolineCycles();infolineSnapshot("reply-final");
        key(L'q','Q');key(L'q','Q');key(L'q','Q');
    } else if (infolineCase=="soak") {
        infolineOverview();infolineMessage(102);
        DWORD started=GetTickCount();
        for (int segment=0;segment<10;++segment) {
            if (segment%2) infolineAnsi();
            std::wstring unicode=frame(),legacy;
            for (int toggle=0;toggle<100;++toggle) {
                std::wstring actual=infolineToggle();
                if (!toggle) legacy=actual;
                infolineExpect(waitFrame(toggle%2?unicode:legacy),"Soak frame identity",segment*100+toggle);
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
        if (infolineCase=="reply-legacy") {
            key(L'^','6');
            for (const wchar_t *p=L"FIDOTEST";*p;++p) key(*p);
            key(L'\r',VK_RETURN);key(0,VK_HOME);key(0,VK_DOWN);key(L'\r',VK_RETURN);
            check(waitText(L"Msg#"),"Open actual legacy conference");
        } else infolineOverview(infolineCase=="reply-edit");
        infolineMessage(infolineCase=="reply-compose"?103:1);
        std::string before=readFile(infolineRoot+L"/up/infoline.rep");
        key(infolineCase=="reply-edit"?L'e':L'r');
        for (int attempt=0;attempt<40;++attempt) {
            std::wstring view=screen();
            if (readFile(infolineRoot+L"/up/infoline.rep")!=before &&
                ConsoleSettings().modesEqual(active) && view.find(L"Subj:")==view.rfind(L"Subj:")) break;
            if (view.find(L"Reply goes to area")!=std::wstring::npos || view.find(L"Make letter private")!=std::wstring::npos ||
                view.find(L"Subj:")!=view.rfind(L"Subj:")) key(L'\r',VK_RETURN);
            else Sleep(200);
        }
        infolineExpect(readFile(infolineRoot+L"/up/infoline.rep")!=before,"Editor actually saves a changed REP");
        infolineExpect(waitText(L"Subj:"),"Return from editing real-packet reply");
        infolineExpect(ConsoleSettings().modesEqual(active),"External editor console modes/code pages restored");
        infolineSnapshot("after-editor");
        key(L'q','Q');key(L'q','Q');
    } else if (infolineCase=="collections") {
        key(0,VK_HOME);key(0,VK_DOWN);key(L'\r',VK_RETURN);
        infolineExpect(waitText(L"by number (45)"),"Personal collection matches independent 45-message index");
        key(0,VK_END);key(L'\r',VK_RETURN);check(waitText(L"Subj:"),"Open personal message");
        infolineExpect(screen().find(L"Mikoláš")!=std::wstring::npos,"Personal collection preserves destination UTF-8 body");
        key(L'q');key(L'q');
        std::ifstream input((infolineRoot+L"/empty-conferences.txt").c_str(),std::ios::binary);
        std::string line;
        while (getline(input,line)) {
            std::wstring name=infolineUtf8(line);
            key(L'^');check(waitText(L"Filter on:"),"Empty-conference filter prompt");
            for (size_t i=0;i<name.size();++i) key(name[i]);
            key(L'\r',VK_RETURN);key(0,VK_HOME);key(0,VK_DOWN);key(L'\r',VK_RETURN);
            infolineExpect(screen().find(L"Area#")!=std::wstring::npos && screen().find(L"by number")==std::wstring::npos,"Empty conference stays in area list");
            infolineSnapshot("empty");key(L'^');key(L'\r',VK_RETURN);
        }
    } else if (infolineCase=="legacy") {
        std::ifstream input((infolineRoot+L"/legacy-conferences.txt").c_str(),std::ios::binary);
        std::string row;
        while (getline(input,row)) {
            size_t first=row.find('\t'),last=row.rfind('\t');
            int conference=atoi(row.substr(0,first).c_str());
            std::wstring name=infolineUtf8(row.substr(first+1,last-first-1));
            key(L'^');check(waitText(L"Filter on:"),"Legacy conference filter prompt");
            for (size_t i=0;i<name.size();++i) key(name[i]);
            key(L'\r',VK_RETURN);key(0,VK_HOME);key(0,VK_DOWN);key(L'\r',VK_RETURN);
            check(waitText(L"Msg#"),"Open populated legacy conference");
            key(0,VK_HOME);key(L'\r',VK_RETURN);check(waitText(L"Subj:"),"Open legacy message");
            infolineExpect(screen().substr(infolineWidth,infolineWidth).find(L"UTF-8")==std::wstring::npos,"Legacy conference keeps legacy mode",conference);
            infolineSnapshot("legacy");key(L'q');key(L'q');
            key(L'^');key(L'\r',VK_RETURN);
        }
    } else if (infolineCase.compare(0,6,"reload")==0) {
        infolineOverview(true);infolineMessage();
        if (infolineCase=="reload-edited" || infolineCase=="reload-composed" || infolineCase=="reload-legacy") {
            key(L'q');key(0,VK_END);key(L'\r',VK_RETURN);key(0,VK_END);
            infolineExpect(waitText(infolineCase=="reload-legacy"?L"Legacy café":L"Příliš žluťoulinkatý kůň úpěl ďábelské ódy."),"Generated REP reloads exact edited text");
        } else {
            infolineExpect(screen().find(L"Mikoláš")!=std::wstring::npos,"Existing REP Czech text reloads intact");
            infolineExpect(screen().find(L"Re: UTF-8 FidoNet - thank You for it")!=std::wstring::npos,"Existing REP complete subject reloads");
        }
        key(L'q','Q');key(L'q','Q');
    }
    infolineExpect(readFile(infolineRoot+L"/mmail.rc")==config,"Campaign leaves configuration unchanged");
    infolineExpect(readFile(infolineRoot+L"/down/testbbs.qwk")==packet,"Campaign leaves copied QWK unchanged");
    if (!mutating) infolineExpect(readFile(infolineRoot+L"/up/infoline.rep")==rep,"Read-only campaign preserves actual REP bytes");
    infolineExpect(ConsoleSettings().modesEqual(active),"Campaign preserves active terminal modes/code pages");
    key(L'q','Q');key(L'q','Q');
}
