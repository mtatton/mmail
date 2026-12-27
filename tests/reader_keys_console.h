/* Reader-only keys; included after the shared console/navigation helpers. */
static void readerKeyChecks(const wchar_t *root)
{
    std::wstring config=std::wstring(root)+L"/mmail.rc";
    std::wstring packet=std::wstring(root)+L"/down/testbbs.qwk";
    std::string before=readFile(config), original=readFile(packet);
    check(waitText(L"All Areas") && navigationWaitSelected(L"Legacy"), "Reader-key fixture is ready");
    key(0,VK_HOME);key(0,VK_DOWN);key(0,VK_DOWN);key(L'\r',VK_RETURN);
    check(waitText(L"by date (newest first)"), "Open current sorted overview");
    key(L'\r',VK_RETURN);check(waitText(L"Subj: Newest"), "Open first message");
    const SHORT widths[]={80,100,120};
    for (int n=0;n<3;++n) {
        check(resizeConsole(widths[n]), "Resize normal reader");
        key(0,VK_END);key(0,VK_LEFT);
        check(waitText(L"All in UTF-8") && navigationWaitSelected(L"Newest"),
              "First-message Left returns to overview with same message selected");
        key(L'\r',VK_RETURN);check(waitText(L"Subj: Newest"), "Reopen first message after boundary return");
        key(0,VK_RIGHT);check(waitText(L"Subj: A equal date"), "Right opens next visible message");
        key(0,VK_LEFT);check(waitText(L"Subj: Newest"), "Left opens previous visible message");
        check(screen().find(L"Příliš žluťoulinkatý")!=std::wstring::npos, "Newly opened UTF-8 message starts at top");
        key(27,VK_ESCAPE);check(waitText(L"All in UTF-8") && navigationWaitSelected(L"Newest"),
                               "Esc returns to overview with current message selected");
        key(0,VK_END);key(L'\r',VK_RETURN);check(waitText(L"Subj: Unknown date"), "Open last message");
        key(0,VK_RIGHT);
        check(waitText(L"All in UTF-8") && navigationWaitSelected(L"Unknown date"),
              "Last-message Right returns to overview with same message selected");
        key(L'\r',VK_RETURN);check(waitText(L"Subj: Unknown date"), "Reopen last message after boundary return");
        key(0,VK_LEFT);check(waitText(L"Subj: Oldest"), "Left works from last message");
        key(27,VK_ESCAPE);check(waitText(L"All in UTF-8") && navigationWaitSelected(L"Oldest"),
                               "Esc preserves last visited message identity");
        key(0,VK_HOME);key(L'\r',VK_RETURN);check(waitText(L"Subj: Newest"), "Return to first message");
    }
    key(27,VK_ESCAPE);check(waitText(L"All in UTF-8"), "Return before filtering");
    key(L'^');check(waitText(L"Filter on:"), "Open message filter");
    for (const wchar_t *p=L"date";*p;++p)key(*p);
    key(L'\r',VK_RETURN);key(0,VK_HOME);key(L'\r',VK_RETURN);
    check(waitText(L"Subj: A equal date"), "Open first filtered message");
    key(0,VK_LEFT);check(waitText(L"All in UTF-8") && navigationWaitSelected(L"A equal date"),
                        "First filtered message Left returns to filtered overview");
    key(L'\r',VK_RETURN);check(waitText(L"Subj: A equal date"), "Reopen first filtered message");
    key(0,VK_RIGHT);check(waitText(L"Subj: Unknown date"), "Right follows visible filter and skips excluded messages");
    key(0,VK_RIGHT);check(waitText(L"All in UTF-8") && navigationWaitSelected(L"Unknown date") &&
                          screen().find(L"| date")!=std::wstring::npos,
                          "Last filtered message Right returns with filter and selection intact");
    key(L'^');check(waitText(L"Filter on:"), "Replace filter with single message");
    for (const wchar_t *p=L"Oldest";*p;++p)key(*p);
    key(L'\r',VK_RETURN);key(L'\r',VK_RETURN);check(waitText(L"Subj: Oldest"), "Open single visible message");
    for (int direction=0;direction<2;++direction) {
        key(0,direction ? VK_RIGHT : VK_LEFT);
        check(waitText(L"All in UTF-8") && navigationWaitSelected(L"Oldest"),
              "Either arrow returns from a single-message view");
        key(L'\r',VK_RETURN);check(waitText(L"Subj: Oldest"), "Reopen single visible message");
    }
    key(L'?');check(waitText(L"Right/+/Enter") && screen().find(L"Esc, Q")!=std::wstring::npos,
                   "Reader help advertises arrows and Escape");key(L'\r',VK_RETURN);
    key(L'v','V');check(waitText(L"ANSI View"), "Dedicated viewer still opens");
    key(27,VK_ESCAPE);check(waitText(L"Subj: Oldest"), "Dedicated viewer Escape still returns to normal reader");
    key(27,VK_ESCAPE);check(waitText(L"All in UTF-8") && navigationWaitSelected(L"Oldest"),
                           "Normal reader Escape returns to message list");
    check(readFile(config)==before && readFile(packet)==original, "Reader keys preserve configuration and original packet");
    key(24,'X',LEFT_CTRL_PRESSED);
}
