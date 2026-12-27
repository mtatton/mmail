/* Included by the native console driver after its screen/key helpers. */
static std::wstring navigationSelected()
{
    refreshOutput();
    CONSOLE_SCREEN_BUFFER_INFO info; GetConsoleScreenBufferInfo(outputHandle, &info);
    COORD size = info.dwSize, origin = {0, 0};
    SMALL_RECT rect = {0, 0, SHORT(size.X-1), SHORT(size.Y-1)};
    std::vector<CHAR_INFO> cells(size.X * size.Y);
    ReadConsoleOutputW(outputHandle, &cells[0], size, origin, &rect);
    std::wstring result;
    for (size_t n = 0; n < cells.size(); ++n)
        if ((cells[n].Attributes & 255) == 0x70) result += cells[n].Char.UnicodeChar;
    return result;
}

static bool navigationWaitSelected(const wchar_t *text)
{
    DWORD start = GetTickCount();
    do {
        if (navigationSelected().find(text) != std::wstring::npos) return true;
        Sleep(25);
    } while (GetTickCount() - start < 4000);
    std::wstring actual = navigationSelected();
    fprintf(report, "Selection mismatch: %u highlighted characters\n", unsigned(actual.size()));
    return false;
}

static void navigationChecks(const wchar_t *root)
{
    std::wstring config = std::wstring(root)+L"/mmail.rc";
    std::wstring packet = std::wstring(root)+L"/down/testbbs.qwk";
    std::string before = readFile(config), original = readFile(packet);
    bool replies = !readFile(std::wstring(root)+L"/up/testbbs.rep").empty();
    if (replies) {
        check(waitText(L"Existing replies found"), "Queued replies are ready");
        key(L'\r',VK_RETURN);
    }
    check(waitText(L"All Areas"), "Default conference mode is All");
    check(navigationWaitSelected(L"Legacy"),
          "Newest conference is selected by message date");
    const SHORT widths[] = {80,100,120};
    for (int n = 0; n < 3; ++n) {
        check(resizeConsole(widths[n]), "Resize newest-first conference list");
        key(0,VK_END);
        check(navigationSelected().find(L"Conference 111") != std::wstring::npos,
              "End selects the final conference, including empty conferences");
        key(0,VK_HOME);
        check(navigationSelected().find(L"REPLY") != std::wstring::npos, "Home selects first conference row");
    }
    key(0,VK_DOWN);key(0,VK_DOWN);key(L'\r',VK_RETURN);
    check(waitText(L"by date (newest first)"), "Default message order is newest date first");
    std::wstring contents = screen();
    check(contents.find(L"Newest Příliš") < contents.find(L"A equal date") &&
          contents.find(L"A equal date") < contents.find(L"Middle") &&
          contents.find(L"Middle") < contents.find(L"Oldest") &&
          contents.find(L"Oldest") < contents.find(L"Unknown date"),
          "Header dates, stable ties and invalid dates define visible message order");
    for (int n = 0; n < 3; ++n) {
        check(resizeConsole(widths[n]), "Resize newest-first message list");
        key(0,VK_END);
        check(navigationSelected().find(L"Unknown date") != std::wstring::npos, "End selects final message");
        key(0,VK_HOME);
        check(navigationSelected().find(L"Newest") != std::wstring::npos, "Home selects newest message");
    }
    key(L'\r',VK_RETURN);check(waitText(L"Subj: Newest"), "Open selected newest UTF-8 message");
    check(screen().find(L"(1 of 5)") != std::wstring::npos, "Reader ordinal follows displayed order");
    key(0,VK_END);check(waitText(L"Long body"), "Reader End scrolls body without changing message");
    key(L'q','Q');check(navigationSelected().find(L"Newest") != std::wstring::npos,
                           "Returning preserves message identity");
    for (int n = 0; n < 3; ++n) {
        key(21,'U',LEFT_CTRL_PRESSED);key(21,'U',LEFT_CTRL_PRESSED);
        check(navigationSelected().find(L"Newest") != std::wstring::npos,
              "UTF-8 switches preserve selected message");
    }
    for (int n = 0; n < 5; ++n) {
        key(L'$');check(navigationSelected().find(L"Newest") != std::wstring::npos,
                       "Sort cycle preserves selected message");
    }
    check(waitText(L"by date (newest first)"), "Sort cycle includes Newest and returns to it");
    check(screen().find(L"All in UTF-8") != std::wstring::npos &&
          screen().find(L"Newest Příliš") != std::wstring::npos && screen().find(L"Oldest") != std::wstring::npos,
          "Default All keeps read and unread messages visible");
    check(readFile(config) == before && readFile(packet) == original,
          "Native navigation preserves configuration and packet bytes");
    if (replies) {
        key(L'q','Q');key(0,VK_HOME);key(L'\r',VK_RETURN);
        check(waitText(L"New reply"), "REPLY collection also uses newest-first order");
        for (int n = 0; n < 2; ++n) {
            key(L'k','K');check(waitText(L"Are you sure"), "Confirm deletion of selected reply");
            key(L'\r',VK_RETURN);
        }
        check(waitText(L"All Areas"), "Deleting final reply returns safely to All conferences");
        key(0,VK_HOME);key(21,'U',LEFT_CTRL_PRESSED);
        check(waitText(L"REPLY is empty."), "Empty REPLY keeps valid list mode and selection");
        key(L'\r',VK_RETURN);
    }
    key(24,'X',LEFT_CTRL_PRESSED);
}
