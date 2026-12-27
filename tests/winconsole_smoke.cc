/* Native Windows console acceptance test; operates on an isolated fixture. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <psapi.h>
#include <stdio.h>
#include <string>
#include <fstream>
#include <iterator>
#include <vector>

static HANDLE inputHandle, outputHandle;
static PROCESS_INFORMATION child;
static FILE *report;
static DWORD keyDelay = 180;
static std::wstring failureDumpName = L"build/windows/failed-screen.utf16";

static void refreshOutput()
{
    // PDCurses may activate a different screen buffer while it is running.
    SECURITY_ATTRIBUTES handles = {sizeof(handles), 0, TRUE};
    HANDLE current = CreateFileW(L"CONOUT$", GENERIC_READ|GENERIC_WRITE,
                                FILE_SHARE_READ|FILE_SHARE_WRITE, &handles, OPEN_EXISTING, 0, 0);
    if (current != INVALID_HANDLE_VALUE) {
        CloseHandle(outputHandle); outputHandle = current;
    }
}

struct ConsoleSettings {
    DWORD inputMode, outputMode;
    UINT inputCP, outputCP;
    CONSOLE_CURSOR_INFO cursor;
    WORD attributes;
    std::wstring title;
    ConsoleSettings() {
        refreshOutput();
        GetConsoleMode(inputHandle, &inputMode); GetConsoleMode(outputHandle, &outputMode);
        inputCP = GetConsoleCP(); outputCP = GetConsoleOutputCP();
        GetConsoleCursorInfo(outputHandle, &cursor);
        CONSOLE_SCREEN_BUFFER_INFO info; GetConsoleScreenBufferInfo(outputHandle, &info);
        attributes = info.wAttributes;
        wchar_t buffer[1024] = {}; GetConsoleTitleW(buffer, 1024); title = buffer;
    }
    bool modesEqual(const ConsoleSettings &other) const {
        return inputMode == other.inputMode && outputMode == other.outputMode &&
               inputCP == other.inputCP && outputCP == other.outputCP;
    }
    bool equal(const ConsoleSettings &other) const {
        return modesEqual(other) && cursor.dwSize == other.cursor.dwSize &&
               cursor.bVisible == other.cursor.bVisible && attributes == other.attributes && title == other.title;
    }
};

static std::wstring screen()
{
    refreshOutput();
    CONSOLE_SCREEN_BUFFER_INFO info;
    if (!GetConsoleScreenBufferInfo(outputHandle, &info)) return L"";
    DWORD cells = info.dwSize.X * info.dwSize.Y, read = 0;
    std::wstring value(cells, L' ');
    COORD origin = {0, 0};
    ReadConsoleOutputCharacterW(outputHandle, &value[0], cells, origin, &read);
    value.resize(read);
    return value;
}

static std::wstring frame()
{
    refreshOutput();
    CONSOLE_SCREEN_BUFFER_INFO info; GetConsoleScreenBufferInfo(outputHandle, &info);
    SMALL_RECT rectangle = info.srWindow;
    COORD size = {SHORT(rectangle.Right-rectangle.Left+1), SHORT(rectangle.Bottom-rectangle.Top+1)};
    COORD origin = {0, 0};
    std::vector<CHAR_INFO> cells(size.X * size.Y);
    if (!ReadConsoleOutputW(outputHandle, &cells[0], size, origin, &rectangle)) return L"";
    std::wstring result;
    // Exclude the clock in the first row; compare every other glyph and color.
    for (size_t i = size.X; i < cells.size(); i++) {
        result += cells[i].Char.UnicodeChar;
        result += wchar_t(cells[i].Attributes);
    }
    return result;
}

static bool waitText(const wchar_t *text, DWORD milliseconds = 8000)
{
    DWORD start = GetTickCount();
    do {
        if (screen().find(text) != std::wstring::npos) return true;
        if (WaitForSingleObject(child.hProcess, 0) == WAIT_OBJECT_0) return false;
        Sleep(50);
    } while (GetTickCount() - start < milliseconds);
    return false;
}

static void key(wchar_t c, WORD vk = 0, DWORD modifiers = 0)
{
    INPUT_RECORD events[2] = {};
    events[0].EventType = events[1].EventType = KEY_EVENT;
    KEY_EVENT_RECORD &pressed = events[0].Event.KeyEvent;
    pressed.bKeyDown = TRUE; pressed.wRepeatCount = 1;
    SHORT layoutKey = VkKeyScanW(c);
    pressed.wVirtualKeyCode = vk ? vk : layoutKey == -1 ? 0 : (WORD)(layoutKey & 255);
    pressed.uChar.UnicodeChar = c; pressed.dwControlKeyState = modifiers;
    events[1].Event.KeyEvent = pressed;
    events[1].Event.KeyEvent.bKeyDown = FALSE;
    DWORD written;
    WriteConsoleInputW(inputHandle, events, 2, &written);
    Sleep(keyDelay);
}

static void check(bool passed, const char *label)
{
    fprintf(report, "%s: %s\n", passed ? "PASS" : "FAIL", label); fflush(report);
    if (!passed) {
        std::wstring snapshot = screen();
        FILE *dump = _wfopen(failureDumpName.c_str(), L"wb");
        if (dump) { fwrite(snapshot.data(), sizeof(wchar_t), snapshot.size(), dump); fclose(dump); }
        TerminateProcess(child.hProcess, 1);
        exit(1);
    }
}

static void staleGlyphs()
{
    refreshOutput();
    CONSOLE_SCREEN_BUFFER_INFO info; GetConsoleScreenBufferInfo(outputHandle, &info);
    COORD position = {SHORT(info.dwSize.X - 15), 10}; DWORD written;
    WriteConsoleOutputCharacterW(outputHandle, L"STALE_GLYPHS", 12, position, &written);
}

static std::string readFile(const std::wstring &path)
{
    std::ifstream file(path.c_str(), std::ios::binary);
    return std::string((std::istreambuf_iterator<char>(file)), std::istreambuf_iterator<char>());
}

static int finish(const ConsoleSettings &original)
{
    check(WaitForSingleObject(child.hProcess, 8000) == WAIT_OBJECT_0, "Application exits normally");
    check(ConsoleSettings().equal(original), "Exit restores original console modes, code pages, cursor, attributes and title");
    CloseHandle(child.hThread); CloseHandle(child.hProcess);
    CloseHandle(inputHandle); CloseHandle(outputHandle);
    FreeConsole();
    fprintf(report, "Native Windows console acceptance checks completed\n"); fclose(report);
    return 0;
}

static bool resizeConsole(SHORT width, bool notify = true, SHORT height = 25)
{
    refreshOutput();
    CONSOLE_SCREEN_BUFFER_INFO info; GetConsoleScreenBufferInfo(outputHandle, &info);
    SMALL_RECT small = {0,0,SHORT(width < info.dwSize.X ? width-1 : info.dwSize.X-1),
                        SHORT(info.dwSize.Y < height ? info.dwSize.Y-1 : height-1)};
    COORD size = {width,height};
    SMALL_RECT desired = {0,0,SHORT(width-1),SHORT(height-1)};
    if (!SetConsoleWindowInfo(outputHandle,TRUE,&small) || !SetConsoleScreenBufferSize(outputHandle,size) ||
        !SetConsoleWindowInfo(outputHandle,TRUE,&desired)) return false;
    if (notify) {
        INPUT_RECORD event = {}; event.EventType = WINDOW_BUFFER_SIZE_EVENT;
        event.Event.WindowBufferSizeEvent.dwSize = size;
        DWORD written; WriteConsoleInputW(inputHandle,&event,1,&written); Sleep(400);
    }
    return true;
}

static std::vector<std::wstring> subjectRows()
{
    refreshOutput();
    CONSOLE_SCREEN_BUFFER_INFO info; GetConsoleScreenBufferInfo(outputHandle,&info);
    std::wstring cells = screen();
    std::vector<std::wstring> rows;
    for (size_t start = 0; start < cells.size(); start += info.dwSize.X) {
        std::wstring row = cells.substr(start,info.dwSize.X);
        if (row.find(L"   102") != std::wstring::npos || row.find(L"   103") != std::wstring::npos) rows.push_back(row);
    }
    return rows;
}

static bool waitFrame(const std::wstring &expected)
{
    // Native console updates can finish after the key event is consumed.
    DWORD start = GetTickCount();
    std::wstring actual;
    do {
        actual = frame();
        if (actual == expected) return true;
        Sleep(25);
    } while (GetTickCount()-start < 1500);
    CONSOLE_SCREEN_BUFFER_INFO info; GetConsoleScreenBufferInfo(outputHandle,&info);
    unsigned differences = 0;
    for (size_t i = 0; i < actual.size() && i < expected.size() && differences < 12; ++i)
        if (actual[i] != expected[i]) {
            size_t cell = i/2 + info.dwSize.X;
            fprintf(report,"Frame difference: row %u col %u %s expected %04x actual %04x\n",
                    unsigned(cell/info.dwSize.X),unsigned(cell%info.dwSize.X), i%2 ? "color" : "glyph",unsigned(expected[i]),unsigned(actual[i]));
            ++differences;
        }
    fflush(report);
    return false;
}

static void subjectChecks(const wchar_t *root, bool toggle)
{
    const std::wstring full = L"Příliš žluťoulinkatý kůň úpěl ďábelské ódy";
    std::wstring config = std::wstring(root)+L"/mmail.rc", packet = std::wstring(root)+L"/down/testbbs.qwk";
    std::string originalConfig = readFile(config), originalPacket = readFile(packet);
    ConsoleSettings active;
    // This packet always supplies NEWFILES.DAT. Wait for its modal prompt;
    // the area list is already visible underneath while startup is finishing.
    check(waitText(L"View bulletins"),"Packet bulletin prompt is ready before conference keys");
    key(L'n','N');
    key(0,VK_END);
    check(waitText(toggle ? L"[Legacy]" : L"[UTF-8]"),"Last real conference is selected before switching");
    if (toggle) {
        key(21,'U',LEFT_CTRL_PRESSED);
        check(waitText(L"[UTF-8]"),"Ctrl+U enables the selected conference before opening its overview");
    }
    key(L'\r',VK_RETURN);
    check(waitText(L"by subject"),"Message overview has finished opening");
    std::vector<std::wstring> first = subjectRows();
    check(first.size() == 2 && first[0].find(full) != std::wstring::npos && first[1].find(full) != std::wstring::npos,
          "Both INFOLINE.010 subjects include the final y before either message is opened");
    const SHORT widths[] = {60,80,100,120};
    for (int index = 0; index < 4; ++index) {
        SHORT width = widths[index];
        check(resizeConsole(width),"Resize native console for subject boundary test");
        int field = (width-20)/2;
        std::wstring expected = int(full.size()) <= field ? full : full.substr(0,field-1)+L"…";
        std::vector<std::wstring> rows = subjectRows();
        bool correct = rows.size() == 2;
        for (size_t row = 0; row < rows.size(); ++row)
            correct = correct && rows[row].find(expected) != std::wstring::npos && rows[row].find(wchar_t(0xfffd)) == std::wstring::npos &&
                      rows[row][width-3] == wchar_t(0x2502) && rows[row][width-1] == wchar_t(0x2502);
        char label[128]; sprintf(label,"%d-column overview preserves UTF-8, ellipsis and both right borders",width);
        check(correct,label);
        sprintf(label,"build/windows/subject-%s-%d.utf16",toggle ? "toggle" : "default",width);
        FILE *snapshot = fopen(label,"wb");
        std::wstring cells = screen();
        if (snapshot) { fwrite(cells.data(),sizeof(wchar_t),cells.size(),snapshot); fclose(snapshot); }
    }
    for (int message = 0; message < 2; ++message) {
        if (message) key(0,VK_DOWN);
        key(L'\r',VK_RETURN);
        check(waitText(L"Subj:") && waitText(full.c_str()),"Reader displays the original complete Czech subject");
        key(L'v','V');
        check(waitText(L"ANSI View"),"ANSI viewer has finished opening before return keys");
        key(L'q','Q');
        check(waitText(L"Subj:"),"ANSI viewer returns to the message reader");
        key(L'q','Q');
        check(waitText(L"by subject"),"Message reader returns to the overview");
        check(subjectRows() == first,"Reader and ANSI visits leave both overview subjects unchanged");
    }
    key(0,VK_HOME);
    std::wstring unicode = frame();
    key(21,'U',LEFT_CTRL_PRESSED);
    std::wstring legacy = frame();
    bool cycles = true;
    for (int cycle = 0; cycle < 20; ++cycle) {
        staleGlyphs(); key(21,'U',LEFT_CTRL_PRESSED);
        if (!waitFrame(unicode)) { cycles = false; break; }
        staleGlyphs(); key(21,'U',LEFT_CTRL_PRESSED);
        if (!waitFrame(legacy)) { cycles = false; break; }
    }
    check(cycles,"20 overview encoding cycles preserve every glyph/color and clear residual characters");
    key(21,'U',LEFT_CTRL_PRESSED);
    key(L'q','Q'); key(0,VK_HOME); key(0,VK_DOWN); key(L'\r',VK_RETURN);
    std::vector<std::wstring> personal = subjectRows();
    check(personal.size() == 2 && personal[0].find(full) != std::wstring::npos && personal[1].find(full) != std::wstring::npos &&
          personal[0].find(L"UTF-8",personal[0].size()-18) != std::wstring::npos && personal[1].find(L"UTF-8",personal[1].size()-18) != std::wstring::npos,
          "Personal collection retains full subjects and the destination Area column");
    check(readFile(config) == originalConfig && readFile(packet) == originalPacket,"Display tests preserve configuration and packet bytes");
    check(ConsoleSettings().modesEqual(active),"Subject display and switching preserve console modes/code pages");
    key(L'q','Q'); key(L'q','Q'); key(L'q','Q');
}

static void clickText(const wchar_t *label)
{
    refreshOutput();
    CONSOLE_SCREEN_BUFFER_INFO info; GetConsoleScreenBufferInfo(outputHandle,&info);
    size_t at = screen().find(label);
    check(at != std::wstring::npos,"Mouse target is visible in native console cells");
    INPUT_RECORD event = {}; event.EventType = MOUSE_EVENT;
    event.Event.MouseEvent.dwMousePosition.X = SHORT(at % info.dwSize.X);
    event.Event.MouseEvent.dwMousePosition.Y = SHORT(at / info.dwSize.X);
    event.Event.MouseEvent.dwButtonState = FROM_LEFT_1ST_BUTTON_PRESSED;
    event.Event.MouseEvent.dwEventFlags = DOUBLE_CLICK;
    DWORD written; WriteConsoleInputW(inputHandle,&event,1,&written);
    event.Event.MouseEvent.dwButtonState = 0;
    event.Event.MouseEvent.dwEventFlags = 0;
    WriteConsoleInputW(inputHandle,&event,1,&written);
    Sleep(500);
}

static void mouseChecks()
{
    ConsoleSettings active;
    check((active.inputMode & ENABLE_MOUSE_INPUT) != 0,"PDCurses enables native mouse input");
    clickText(L"UTF-8");
    check(waitText(L"Mouse subject"),"Native mouse opens the selected conference");
    clickText(L"Mouse subject");
    check(waitText(L"Subj:"),"Native mouse opens the selected message");
    key(21,'U',LEFT_CTRL_PRESSED); key(21,'U',LEFT_CTRL_PRESSED);
    check(ConsoleSettings().modesEqual(active),"Encoding switches preserve enabled mouse input and console modes");
    key(L'q','Q'); key(L'q','Q'); key(L'q','Q'); key(L'q','Q');
}

static void replyChecks(const wchar_t *root)
{
    const wchar_t *sentence = L"Příliš žluťoulinkatý kůň úpěl ďábelské ódy.";
    std::wstring config = std::wstring(root) + L"/mmail.rc", rep = std::wstring(root) + L"/up/testbbs.rep";
    std::string originalConfig = readFile(config), originalRep = readFile(rep);
    key(L'\r', VK_RETURN); key(0, VK_HOME);
    ConsoleSettings active;
    check(screen().find(L"QWKE replies [Mixed]") != std::wstring::npos, "REPLY aggregates mixed destination encodings");
    std::wstring before = frame();
    key(21, 'U', LEFT_CTRL_PRESSED);
    std::wstring popup = screen();
    check(popup.find(L"[Legacy] 101") < popup.find(L"[UTF-8]  161"), "REPLY chooser sorts external conference numbers");
    key(0, VK_END); staleGlyphs(); key(27, VK_ESCAPE);
    check(frame() == before, "Cancelling REPLY chooser preserves every glyph, color, counter and focus");
    key(21, 'U', LEFT_CTRL_PRESSED); key(L'\r', VK_RETURN);
    check(screen().find(L"QWKE replies [UTF-8]") != std::wstring::npos, "Enter toggles the sorted first destination only");
    key(21, 'U', LEFT_CTRL_PRESSED); key(0, VK_END); key(L'\r', VK_RETURN);
    check(screen().find(L"QWKE replies [Mixed]") != std::wstring::npos, "End selects the other destination to toggle");
    key(21, 'U', LEFT_CTRL_PRESSED);
    popup = screen();
    check(popup.find(L"[UTF-8]  101") != std::wstring::npos && popup.find(L"[Legacy] 161") != std::wstring::npos,
          "Each chooser action changes only its selected conference");
    key(L'\r', VK_RETURN);
    check(screen().find(L"QWKE replies [Legacy]") != std::wstring::npos, "REPLY aggregates all legacy destinations");
    key(L'\r', VK_RETURN);  // first queued reply belongs to 161
    key(21, 'U', LEFT_CTRL_PRESSED);
    check(screen().find(L"REPLY conference encoding") == std::wstring::npos, "Focused reply toggles its own destination without a chooser");
    key(L'\r', VK_RETURN);
    check(waitText(sentence), "Focused reply displays the exact Czech sentence");
    key(L'v', 'V');
    check(waitText(sentence), "Reply ANSI viewer uses the destination encoding");
    bool repeated = true;
    for (int cycle = 0; cycle < 8; ++cycle) {
        staleGlyphs(); key(21, 'U', LEFT_CTRL_PRESSED);
        repeated = repeated && screen().find(sentence) == std::wstring::npos && screen().find(L"STALE_GLYPHS") == std::wstring::npos;
        staleGlyphs(); key(21, 'U', LEFT_CTRL_PRESSED);
        repeated = repeated && screen().find(sentence) != std::wstring::npos && screen().find(L"STALE_GLYPHS") == std::wstring::npos;
    }
    check(repeated, "Eight reply ANSI cycles redraw both encodings without residual characters");
    check(readFile(config) == originalConfig && readFile(rep) == originalRep, "REPLY toggles preserve configuration and existing REP bytes");
    check(ConsoleSettings().modesEqual(active), "REPLY toggles leave console modes and code pages unchanged");
    key(L'q', 'Q'); key(L'q', 'Q'); key(L'q', 'Q'); key(L'q', 'Q'); key(L'q', 'Q');
}

#include "infoline_console.h"
#include "ansi_console.h"
#include "navigation_console.h"
#include "reader_keys_console.h"

static void metadataVisible(bool shown)
{
    const wchar_t *markers[] = {L"@MSGID: 2:423/81.44 84110f2b", L"@TID: Mystic BBS 1.12 A47",
        L"@TZUTC: 0200", L"@CHRS: UTF-8 4", L"SEEN-BY: 423/81 99", L"@PATH: 423/81"};
    std::wstring contents = screen();
    for (size_t i=0; i<sizeof markers/sizeof markers[0]; ++i)
        check((contents.find(markers[i])!=std::wstring::npos)==shown,"X controls technical line visibility");
    check(contents.find(L"MP> @CHRS: quoted example")!=std::wstring::npos,"Quoted kludge remains body text");
    check(contents.find(L"@MSGIDish: ordinary text")!=std::wstring::npos,"Unknown printable @ text stays visible");
    check(contents.find(shown?L"F3 Details:ON":L"F3 Details:OFF")!=std::wstring::npos,"Details toggle state is visible");
}

static void metadataChecks(const wchar_t *root)
{
    key(L'\r',VK_RETURN);key(L'\r',VK_RETURN);
    check(waitText(L"Subj:"),"Open metadata fixture");
    ConsoleSettings active;
    key(L'+');key(L'+');
    check(waitText(L"No metadata"),"Open message containing quoted examples only");
    key(0,VK_F3);
    check(waitText(L"F3 Details:ON(none)"),"F3 confirms ON when packet has no metadata");
    key(L'v','V');
    check(waitText(L"F3 Details:ON(none)"),"ANSI inherits no-metadata feedback");
    key(L'h','H');
    check(waitText(L"F3 Details:OFF"),"H hides details in ANSI viewer");
    key(L'q','Q');
    key(L'x','X');
    check(waitText(L"F3 Details:ON(none)"),"X confirms no metadata in normal reader");
    key(0,VK_F3);key(L'-');key(L'-');
    for (int encoding=0; encoding<2; ++encoding) {
        for (int ansi=0; ansi<2; ++ansi) {
            if (ansi) key(L'v','V');
            metadataVisible(false);
            key(L'?');
            check(waitText(L"F3,X,H - Kludges/SEEN-BY"),"Help documents all metadata keys");
            key(L'\r',VK_RETURN);
            std::wstring normal=frame(),extra;
            for (int cycle=0;cycle<12;++cycle) {
                if (cycle%3==2) key(0,VK_F3);
                else key(cycle%2?L'h':L'x',cycle%2?'H':'X');
                metadataVisible(true);
                if (!cycle) extra=frame();
                check(frame()==extra,"Repeated X/H-on preserves all glyphs and colors");
                key(cycle%2?L'x':L'h',cycle%2?'X':'H');metadataVisible(false);
                check(frame()==normal,"Repeated X/H-off restores all glyphs and colors");
            }
            key(L'x','X');metadataVisible(true);
            if (ansi) {
                key(L'q','Q');metadataVisible(true);
            } else {
                key(L'v','V');metadataVisible(true);key(L'q','Q');metadataVisible(true);
            }
            key(L'x','X');metadataVisible(false);
        }
        key(21,'U',LEFT_CTRL_PRESSED);
    }
    for (SHORT width=60;width<=120;width+=20) {
        check(resizeConsole(width),"Resize metadata reader");
        key(L'x','X');metadataVisible(true);key(L'x','X');metadataVisible(false);
    }
    key(L'x','X');key(L'+');metadataVisible(true);
    check(ConsoleSettings().modesEqual(active),"X leaves active console modes and code pages intact");
    key(L'r','R');key(L'\r',VK_RETURN);key(L'\r',VK_RETURN);Sleep(1200);
    check(waitText(L"Subj:"),"Return from metadata reply editor");
    std::string config=readFile(std::wstring(root)+L"/mmail.rc");
    check(config.find("Utf8Conferences: TESTBBS/161")!=std::string::npos,"X does not alter conference configuration");
    key(L'q','Q');key(L'q','Q');key(L'q','Q');
}

int wmain(int argc, wchar_t **argv)
{
    if (argc != 3 && argc != 4) return 2;
    if (!wcscmp(argv[1], L"--editor") || !wcscmp(argv[1], L"--legacy-editor")) {
        FILE *draft = _wfopen(argv[2], L"ab");
        if (!draft) return 3;
        const char *text = !wcscmp(argv[1], L"--legacy-editor") ? "\nLegacy caf\xe9\n" : "\nPříliš žluťoulinkatý kůň úpěl ďábelské ódy.\n";
        fputs(text, draft); fclose(draft);
        SetConsoleCP(65001); SetConsoleOutputCP(65001);
        SetConsoleMode(GetStdHandle(STD_INPUT_HANDLE), ENABLE_LINE_INPUT|ENABLE_ECHO_INPUT|ENABLE_PROCESSED_INPUT);
        SetConsoleMode(GetStdHandle(STD_OUTPUT_HANDLE), ENABLE_PROCESSED_OUTPUT|ENABLE_WRAP_AT_EOL_OUTPUT);
        SetConsoleTitleW(L"Changed by test editor");
        return 0;
    }
    bool replyMode = argc == 4 && !wcscmp(argv[3], L"--replies");
    bool mouseMode = argc == 4 && !wcscmp(argv[3], L"--mouse");
    bool subjectToggle = argc == 4 && !wcscmp(argv[3], L"--subjects-toggle");
    bool subjectMode = subjectToggle || (argc == 4 && !wcscmp(argv[3], L"--subjects"));
    bool infolineMode = argc == 4 && !wcscmp(argv[3], L"--infoline");
    bool metadataMode = argc == 4 && !wcscmp(argv[3], L"--metadata");
    bool ansiMode = argc == 4 && !wcscmp(argv[3], L"--ansi");
    bool navigationMode = argc == 4 && !wcscmp(argv[3], L"--navigation");
    bool readerKeysMode = argc == 4 && !wcscmp(argv[3], L"--reader-keys");
    bool navigationReplies = navigationMode && !readFile(std::wstring(argv[2])+L"/up/testbbs.rep").empty();
    if (infolineMode || metadataMode || ansiMode || navigationMode || readerKeysMode) {
        report = _wfopen((std::wstring(argv[2])+L"/report.log").c_str(),L"wb");
        failureDumpName = std::wstring(argv[2])+L"/failure.utf16";
        keyDelay = ansiMode ? 80 : 180;
    } else report = fopen(subjectMode ? subjectToggle ? "build/windows/console-subjects-toggle.log" : "build/windows/console-subjects.log" :
                   replyMode ? "build/windows/console-replies.log" : mouseMode ? "build/windows/console-mouse.log" : "build/windows/console-smoke.log", "wb");
    if (!report) return 2;
    SetEnvironmentVariableW(L"MMAIL", argv[2]);
    std::wstring configuration = std::wstring(argv[2]) + L"/mmail.rc";
    std::ifstream beforeFile(configuration.c_str(), std::ios::binary);
    std::string before((std::istreambuf_iterator<char>(beforeFile)), std::istreambuf_iterator<char>());
    beforeFile.close();
    std::wstring command = L"\"" + std::wstring(argv[1]) + L"\" \"" + argv[2] + L"/down/testbbs.qwk\"";
    FreeConsole();
    if (!AllocConsole()) { fprintf(report, "AllocConsole error: %lu\n", GetLastError()); return 1; }
    ShowWindow(GetConsoleWindow(), SW_HIDE);
    SECURITY_ATTRIBUTES handles = {sizeof(handles), 0, TRUE};
    inputHandle = CreateFileW(L"CONIN$", GENERIC_READ|GENERIC_WRITE, FILE_SHARE_READ|FILE_SHARE_WRITE, &handles, OPEN_EXISTING, 0, 0);
    outputHandle = CreateFileW(L"CONOUT$", GENERIC_READ|GENERIC_WRITE, FILE_SHARE_READ|FILE_SHARE_WRITE, &handles, OPEN_EXISTING, 0, 0);
    SetConsoleCP(437); SetConsoleOutputCP(850);
    SetConsoleTitleW(L"MultiMail terminal restoration test");
    ConsoleSettings original;
    if (subjectMode) check(resizeConsole(120,false),"Prepare 120-column native console");
    if (ansiMode) check(resizeConsole(100,false),"Prepare native BBS_ADS console");
    if (navigationMode) check(resizeConsole(120,false),"Prepare native navigation console");
    if (readerKeysMode) check(resizeConsole(120,false),"Prepare native reader-key console");
    if (infolineMode) infolineConfigure(argv[2]);
    STARTUPINFOW startup = {}; startup.cb = sizeof(startup);
    startup.dwFlags = STARTF_USESHOWWINDOW|STARTF_USESTDHANDLES; startup.wShowWindow = SW_HIDE;
    startup.hStdInput = inputHandle; startup.hStdOutput = startup.hStdError = outputHandle;
    BOOL launched = CreateProcessW(0, &command[0], 0, 0, TRUE, 0, 0, 0, &startup, &child);
    if (!launched) { fprintf(report, "CreateProcess error: %lu\n", GetLastError()); return 1; }
    check(waitText(infolineMode ? L"Existing replies found" : subjectMode ? L"Infolinka BBS" : (replyMode || navigationReplies) ? L"Existing replies found" : L"UTF8 Test BBS",30000), "Native Windows application opened QWKE fixture");
    check(ConsoleSettings().title == L"MultiMail 0.51.1-utf8" && screen().find(L"MultiMail 0.51.1-utf8") != std::wstring::npos,
          "Screen border and native console title use MultiMail 0.51.1-utf8");
    if (infolineMode) {
        infolineChecks(argv[2]);
        int result = finish(original);
        return infolineFailures ? 1 : result;
    }
    if (navigationMode) {
        navigationChecks(argv[2]);
        return finish(original);
    }
    if (readerKeysMode) {
        readerKeyChecks(argv[2]);
        return finish(original);
    }
    if (replyMode) {
        replyChecks(argv[2]);
        return finish(original);
    }
    if (subjectMode) {
        subjectChecks(argv[2],subjectToggle);
        return finish(original);
    }
    if (metadataMode) {
        metadataChecks(argv[2]);
        return finish(original);
    }
    if (ansiMode) {
        ansiChecks(argv[2]);
        return finish(original);
    }
    if (mouseMode) {
        mouseChecks();
        return finish(original);
    }
    key(0, VK_HOME); key(21, 'U', LEFT_CTRL_PRESSED);
    check(waitText(L"REPLY is empty."), "Empty REPLY gives a useful conference selection message");
    key(L'\r', VK_RETURN); key(0, VK_DOWN);
    key(L'\r', VK_RETURN); Sleep(300);
    key(L'\r', VK_RETURN);
    check(waitText(L"Subj:"), "Opened the first conference and message");
    const wchar_t *sentence = L"Příliš žluťoulinkatý kůň úpěl ďábelské ódy.";
    check(screen().find(sentence) == std::wstring::npos, "UTF-8 remains optional by default");
    ConsoleSettings active;
    std::wstring legacyMessage = frame();
    staleGlyphs();
    key(21, 'U', LEFT_CTRL_PRESSED);
    check(waitText(sentence), "Ctrl+U displays the exact Czech sentence");
    check(screen().find(L"STALE_GLYPHS") == std::wstring::npos, "Legacy-to-UTF-8 switch clears physical glyph debris");
    std::wstring unicodeMessage = frame();
    bool repeatedMessages = true;
    for (int cycle = 0; cycle < 16; cycle++) {
        key(21, 'U', LEFT_CTRL_PRESSED); repeatedMessages = repeatedMessages && frame() == legacyMessage;
        key(21, 'U', LEFT_CTRL_PRESSED); repeatedMessages = repeatedMessages && frame() == unicodeMessage;
    }
    check(repeatedMessages, "16 complete message cycles preserve every glyph and color in both encodings");
    key(L'v', 'V');
    check(waitText(L"Červená řádka"), "Unicode ANSI viewer preserves Czech text");
    check(waitText(L"あいうえお"), "Unicode ANSI viewer preserves UTF-8 E3 sequences");
    std::wstring unicodeAnsi = frame();
    staleGlyphs(); key(21, 'U', LEFT_CTRL_PRESSED);
    check(screen().find(L"STALE_GLYPHS") == std::wstring::npos, "ANSI UTF-8-to-legacy switch repaints the complete console");
    std::wstring legacyAnsi = frame();
    staleGlyphs(); key(21, 'U', LEFT_CTRL_PRESSED);
    check(waitText(sentence) && screen().find(L"STALE_GLYPHS") == std::wstring::npos, "ANSI legacy-to-UTF-8 switch repaints the complete console");
    bool repeatedAnsi = frame() == unicodeAnsi;
    for (int cycle = 0; cycle < 16; cycle++) {
        key(21, 'U', LEFT_CTRL_PRESSED); repeatedAnsi = repeatedAnsi && frame() == legacyAnsi;
        key(21, 'U', LEFT_CTRL_PRESSED); repeatedAnsi = repeatedAnsi && frame() == unicodeAnsi;
    }
    check(repeatedAnsi, "16 complete ANSI cycles preserve every glyph and color in both encodings");
    bool scrolledAnsi = true;
    std::wstring endFrame;
    for (int cycle = 0; cycle < 12; cycle++) {
        key(21, 'U', LEFT_CTRL_PRESSED); key(0, VK_END); key(21, 'U', LEFT_CTRL_PRESSED);
        scrolledAnsi = scrolledAnsi && screen().find(L"あいうえお") != std::wstring::npos;
        if (!cycle) endFrame = frame();
        else scrolledAnsi = scrolledAnsi && frame() == endFrame;
    }
    check(scrolledAnsi, "12 scrolled ANSI cycles clamp the new layout and preserve the complete frame");
    key(0, VK_HOME);
    key(L'q', 'Q'); Sleep(300);
    staleGlyphs();
    key(21, 'U', LEFT_CTRL_PRESSED); Sleep(300);
    check(screen().find(sentence) == std::wstring::npos, "Second Ctrl+U restores legacy interpretation");
    check(screen().find(L"STALE_GLYPHS") == std::wstring::npos, "UTF-8-to-legacy switch clears physical glyph debris");
    key(21, 'U', LEFT_CTRL_PRESSED);
    check(waitText(sentence), "UTF-8 can be enabled again without accumulated conversion");
    check(ConsoleSettings().modesEqual(active), "Ctrl+U leaves console modes and code pages unchanged");
    std::ifstream afterFile(configuration.c_str(), std::ios::binary);
    std::string after((std::istreambuf_iterator<char>(afterFile)), std::istreambuf_iterator<char>());
    check(before == after, "Session toggle does not write configuration");
    key(L'q', 'Q'); key(L'q', 'Q'); key(0, VK_END); key(L'\r', VK_RETURN); key(L'\r', VK_RETURN);
    key(L'c', 'C');
    check(waitText(L"Legacy café"), "Legacy CP437 console remains readable in the wide build");
    key(L'v', 'V');
    check(waitText(L"Red café"), "Legacy CP437 mixed-color ANSI text remains readable");
    key(L'q', 'Q'); key(L'q', 'Q'); key(L'q', 'Q'); key(0, VK_HOME); key(0, VK_DOWN); key(L'\r', VK_RETURN); key(L'\r', VK_RETURN);
    key(L'e', 'E'); Sleep(300); key(L'\r', VK_RETURN);
    check(waitText(L"Subj:"), "UTF-8 reply header is editable");
    CONSOLE_SCREEN_BUFFER_INFO fieldInfo;
    GetConsoleScreenBufferInfo(outputHandle, &fieldInfo);
    SHORT fieldRow = fieldInfo.dwCursorPosition.Y;
    for (const wchar_t *c = sentence; *c; c++) key(*c);
    GetConsoleScreenBufferInfo(outputHandle, &fieldInfo);
    std::wstring field(fieldInfo.dwSize.X, L' '); DWORD fieldRead;
    COORD fieldStart = {0, fieldRow};
    ReadConsoleOutputCharacterW(outputHandle, &field[0], field.size(), fieldStart, &fieldRead);
    check(field.find(sentence) != std::wstring::npos, "Native wide-character keyboard input accepts the Czech sentence");
    key(wchar_t(0xd83d)); key(wchar_t(0xde42));
    ReadConsoleOutputCharacterW(outputHandle, &field[0], field.size(), fieldStart, &fieldRead);
    check(field.find(L"\xd83d\xde42") != std::wstring::npos, "Native keyboard combines UTF-16 surrogate pairs into UTF-8");
    key(L'\r', VK_RETURN); Sleep(1000);
    check(ConsoleSettings().modesEqual(active), "External editor console changes are restored");
    check(ConsoleSettings().title == L"MultiMail 0.51.1-utf8", "Build identity returns after external editor changes the title");
    key(L'q', 'Q'); key(L'q', 'Q'); key(0, VK_HOME);
    check(screen().find(L"QWKE replies [UTF-8]") != std::wstring::npos, "Newly composed reply registers its UTF-8 destination");
    bool single = true;
    std::wstring utf8Reply = frame(), legacyReply;
    for (int cycle = 0; cycle < 8; ++cycle) {
        staleGlyphs(); key(21, 'U', LEFT_CTRL_PRESSED);
        if (!cycle) legacyReply = frame();
        single = single && frame() == legacyReply && screen().find(L"QWKE replies [Legacy]") != std::wstring::npos;
        staleGlyphs(); key(21, 'U', LEFT_CTRL_PRESSED);
        single = single && frame() == utf8Reply;
    }
    check(single, "Eight single-destination REPLY cycles preserve the complete frame");
    key(L'\r', VK_RETURN); key(L'\r', VK_RETURN);
    check(waitText(sentence), "Queued reply displays Czech after switching its REPLY row");
    key(L'q', 'Q'); key(L'q', 'Q'); key(L'q', 'Q'); key(L'q', 'Q');
    return finish(original);
}
