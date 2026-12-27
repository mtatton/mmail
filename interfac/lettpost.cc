/*
 * MultiMail offline mail reader
 * message editing (continuation of the LetterWindow class)

 Copyright 1996 Kolossvary Tamas <thomas@tvnet.hu>
 Copyright 1997 John Zero <john@graphisoft.hu>
 Copyright 1997-2018 William McBrine <wmcbrine@gmail.com>
 Distributed under the GNU General Public License, version 3 or later. */

#include "interfac.h"
#include <sstream>
#include <iomanip>
#include <limits.h>

struct SplitReplyPart {
    std::string filename, subject;
    long length;
    SplitReplyPart() : length(0) {}
};

static bool readDraft(const char *name, std::string &out)
{
    FILE *file = fopen(name, "rb");
    if (!file) return false;
    char buffer[4096]; size_t count;
    out.clear();
    while ((count = fread(buffer, 1, sizeof buffer, file)) != 0) out.append(buffer, count);
    bool good = !ferror(file);
    fclose(file);
    return good;
}

static bool writeDraft(const char *name, const std::string &text)
{
    FILE *file = fopen(name, "wb");
    if (!file) return false;
    bool good = fwrite(text.data(), 1, text.size(), file) == text.size();
    return fclose(file) == 0 && good;
}

static void copyHeader(char *destination, const char *source, size_t limit, bool utf8)
{
    std::string value = source ? source : "";
    value = utf8 ? textcodec::prefix(textcodec::clean(value), limit) : value.substr(0, limit);
    strcpy(destination, value.c_str());
}

static void draftError(const char *message, const char *filename)
{
    mm.resourceObject->retainDrafts();
    ui->nonFatalError((std::string(message) + "; draft retained: " + filename).c_str());
}

static std::string draftAsset(const std::string &text, bool utf8)
{
    if (!utf8 || textcodec::valid(text)) return text;
    return textcodec::to_utf8(text, isoConsole ? TextLatin1 : TextCP437);
}

void LetterWindow::set_Letter_Params(net_address &nm, const char *to)
{
    NM = nm;
    delete[] To;
    To = strdupplus(to);
}

void LetterWindow::QuoteText(FILE *reply)
{
    char TMP[81];
    int i;
    bool inet = !(!(mm.areaList->getType() & INTERNET));
    const char *From = mm.letterList->getFrom();

    int width = mm.resourceObject->getInt(QuoteWrapCols);
    if ((width < 20) || (width > 80))
        width = 78;
    width -= inet ? 2 : 6;

    char c;
    const char *s, *quotestr = mm.resourceObject->get(inet ? InetQuote :
                                                      QuoteHead);

    // Format header:

    while ((c = *quotestr++) != 0) {
        if (c != '%')
            fputc(c, reply);
        else {
            s = 0;
            switch (tolower(*quotestr)) {
            case 'f':
                s = From;
                break;
            case 't':
                s = mm.letterList->getTo();
                break;
            case 'd':
                s = mm.letterList->getDate();
                break;
            case 's':
                s = mm.letterList->getSubject();
                break;
            case 'a':
                s = mm.areaList->getDescription();
                break;
            case 'n':
                s = "\n";
                break;
            case '%':
                s = "%";
            }
            if (s) {
                std::string value = mm.letterList->encoding() == TextUTF8 ?
                    textcodec::prefix(textcodec::clean(s), 80) : std::string(s).substr(0, 80);
                strcpy(TMP, value.c_str());
                letterconv_in(TMP);
                fputs(TMP, reply);
                quotestr++;
            }
        }
    }
    fputs("\n\n", reply);

    // Set quote initials if necessary:

    if (!inet && mm.letterList->encoding() == TextUTF8) {
        std::string name = textcodec::clean(From), initials;
        bool word = true;
        int count = 0;
        for (size_t p = 0; p < name.size() && count < 3;) {
            unsigned long c = textcodec::next(name, p);
            if (c == ' ') word = true;
            else if (word) { initials += textcodec::encode(c); word = false; count++; }
        }
        sprintf(TMP, " %s> ", initials.c_str());
    } else if (!inet) {
        char initials[4];

        // Start off with the first two letters of the name
        strncpy(initials, From, 2);
        initials[2] = '\0';
        initials[3] = '\0';

        // Find the first letters of each of the second and last
        // words in the name, if available
        i = 1;
        for (int j = 1; j < 3; j++) {
            bool end = false;
            while (From[i] && !end) {
                if ((From[i - 1] == ' ') && (From[i] != ' ')) {
                    initials[j] = From[i];
                    if (j == 1)
                        end = true;
                }
                i++;
            }
        }

        letterconv_in(initials);
        sprintf(TMP, " %s> ", initials);
    } else
        strcpy(TMP, "> ");

    // Output quoted text:

    MakeChain(width, true, true);

    for (i = 0; i < NumOfLines; i++) {
        Line *curr = linelist[i];

        if (!((Sigline == curr->attr) ||
            (!curr->length && (i < (NumOfLines - 1)) &&
            (Sigline == linelist[i + 1]->attr) ))) {

            fputs(curr->length ? ((Quoted == curr->attr) ?
                  (inet ? ">" : ((curr->text[0] == ' ') ? "" : " ")) :
                  TMP) : (inet ? ">" : ""), reply);

            curr->out(reply);
        }
    }

    MakeChain(COLS);
}

int LetterWindow::HeaderLine(ShadowedWin &win, char *buf, int limit,
                             int pos, coltype color)
{
    win.setUtf8(mm.areaList->encoding() == TextUTF8);
    if (mm.areaList->encoding() == TextUTF8) limit *= 4;
    areaconv_in(buf);
    int getit = win.getstring(pos, 8, buf, limit, color, color);
    areaconv_out(buf);
    return getit;
}

int LetterWindow::EnterHeader(char *FROM, char *TO, char *SUBJ, bool &privat)
{
    static const char *noyes[] = { "No", "Yes" };

    char NETADD[1024];
    int result, current, maxitems = 2;
    bool end = false;
    bool hasNet = mm.areaList->isEmail();
    bool hasNews = mm.areaList->isUsenet();
    bool hasTo = hasNews || mm.areaList->hasTo();

    if (hasNet) {
        sprintf(NETADD, "%.99s", (const char *) NM);
        maxitems++;
    } else
        NM.isSet = false;

    if (hasTo)
        maxitems++;

    ShadowedWin rep_header(maxitems + 2, COLS - 4, (LINES / 2) - 3, C_LETEXT);
    rep_header.setUtf8(mm.areaList->encoding() == TextUTF8);

    rep_header.put(1, 2, "From:");
    if (hasTo)
        rep_header.put(2, 2, "  To:");
    if (hasNet)
        rep_header.put(3, 2, "Addr:");
    rep_header.put(maxitems, 2, "Subj:");

    rep_header.attrib(C_LEGET2);
    areaconv_in(FROM);
    rep_header.put(1, 8, FROM, 69);
    areaconv_out(FROM);

    if (hasNet && !NM.isSet) {
        //NM.isInternet = mm.areaList->isInternet();
        TO[0] = '\0';
        current = 1;
    } else {
        if (hasTo) {
            rep_header.attrib(C_LEGET1);
            areaconv_in(TO);
            rep_header.put(2, 8, TO, 69);
            areaconv_out(TO);
        }
        if (hasNet) {
            rep_header.attrib(C_LEGET2);
            areaconv_in(NETADD);
            rep_header.put(3, 8, NETADD, 69);
            areaconv_out(NETADD);
        }
        current = maxitems - 1;
    }

    rep_header.update();

    do {
        result = HeaderLine(rep_header, (current == (maxitems - 1)) ?
            SUBJ : (((current == 2) && hasNet) ? NETADD : ((current &&
            hasTo) ? TO : FROM)), ((current == 1) && hasNews) ? 512 :
            ((current == (maxitems - 1)) ? mm.areaList->maxSubLen() :
            (((current == 2) && NM.isInternet) ? 72 :
            mm.areaList->maxToLen())), current + 1, (current & 1) ?
            C_LEGET1 : C_LEGET2);

        switch (result) {
        case 0:
            end = true;
            break;
        case 1:
            current++;
            if (current == maxitems)
                end = true;
            break;
        case 2:
            if (current > 0)
                current--;
            break;
        case 3:
            if (current < maxitems - 1)
                current++;
        }
    } while (!end);

    if (result) {
        int pmode = (!hasNet ? mm.areaList->hasPublic() : 0) +
                    ((mm.areaList->hasPrivate() &&
                    !mm.areaList->isUsenet()) ? 2 : 0);

        if (hasNet)
            NM = NETADD;

        switch (pmode) {
        case 1:
            privat = false;
            break;
        case 2:
            privat = true;
            break;
        case 3:
            if (!ui->WarningWindow("Make letter private?", privat ? 0 : noyes))
                privat = !privat;
        }
    }
    return result;
}

long LetterWindow::reconvert(const char *reply_filename)
{
    std::string data;
    if (!readDraft(reply_filename, data)) {
        draftError("Cannot read draft", reply_filename);
        return -1;
    }
    if (utf8Draft) {
        if (data.compare(0, 3, "\xef\xbb\xbf") == 0) data.erase(0, 3);
        if (!textcodec::valid(data)) {
            draftError("Editor saved invalid UTF-8", reply_filename);
            return -1;
        }
        std::string encoded;
        if (!textcodec::from_utf8(data, mm.areaList->encoding(), encoded)) {
            draftError("Destination encoding cannot represent this reply", reply_filename);
            return -1;
        }
        data.swap(encoded);
    } else if (!data.empty()) {
        std::vector<char> buffer(data.begin(), data.end());
        buffer.push_back(0);
        areaconv_out(&buffer[0]);
        data.assign(&buffer[0], data.size());
    }
    std::string normalized;
    for (size_t i = 0; i < data.size(); i++) {
        if (data[i] == '\r') {
            normalized += '\n';
            if (i + 1 < data.size() && data[i+1] == '\n') i++;
        } else normalized += data[i];
    }
    while (!normalized.empty() && normalized[normalized.size()-1] == '\n')
        normalized.erase(normalized.size()-1);
    char *outname = mytmpnam(), *backup = mytmpnam();
    bool written = writeDraft(outname, normalized);
    if (!written || rename(reply_filename, backup)) {
        remove(outname); delete[] outname; delete[] backup;
        draftError("Cannot replace draft", reply_filename);
        return -1;
    }
    if (rename(outname, reply_filename)) {
        bool restored = rename(backup, reply_filename) == 0;
        draftError("Cannot replace draft", restored ? reply_filename : backup);
        remove(outname); delete[] outname; delete[] backup;
        return -1;
    }
    remove(backup); delete[] outname; delete[] backup;
    return normalized.size();
}

void LetterWindow::setToFrom(char key, char *TO, char *FROM)
{
    char format[32];
    sprintf(format, "%%.%ds", mm.areaList->maxToLen() * (mm.areaList->encoding() == TextUTF8 ? 4 : 1));

    bool usealias = mm.areaList->getUseAlias();
    if (usealias) {
        const char *name = mm.packet->getAliasName();
        sprintf(FROM, format, name ? name : "");
        if (!FROM[0])
            usealias = false;
    }
    if (!usealias) {
        const char *name = mm.packet->getLoginName();
        sprintf(FROM, format, name ? name : "");
    }

    if (mm.areaList->isUsenet()) {
        const char *newsgrps = 0;

        if (key != 'E') {
            newsgrps = mm.letterList->getFollow();
            if (!newsgrps)
                newsgrps = mm.letterList->getNewsgrps();
        }
        if (!newsgrps)
            newsgrps = mm.areaList->getDescription();

        sprintf(TO, "%.512s", newsgrps);
    } else
        if (key == 'E')
            strcpy(TO, (To ? To : "All"));
        else
            if (mm.areaList->isInternet()) {
                if (key == 'O') {
                    sprintf(TO, format, fromName(mm.letterList->getTo()));
                    NM = fromAddr(mm.letterList->getTo());
                } else {
                    const char *rep = mm.letterList->getReply();

                    sprintf(TO, format, mm.letterList->getFrom());
                    if (rep)
                        NM = fromAddr(rep);
                }
            } else
                sprintf(TO, format, (key == 'O') ? mm.letterList->getTo() :
                        mm.letterList->getFrom());
    if (mm.areaList->encoding() == TextUTF8) {
        copyHeader(FROM, FROM, 2048, true);
        copyHeader(TO, TO, 2048, true);
    }
}

void LetterWindow::EnterLetter(int replyto_area, char key)
{
    FILE *reply;
    char FROM[4096], TO[4096], SUBJ[4096];
    const char *orig_id;

    long replen, replyto_num;
    bool privat;

    mm.areaList->gotoArea(replyto_area);
    bool sourceUtf8 = key != 'E' && mm.letterList->encoding() == TextUTF8;
    utf8Draft = sourceUtf8 || mm.areaList->encoding() == TextUTF8;

    bool news = mm.areaList->isUsenet();
    bool inet = news || mm.areaList->isInternet();

    // HEADER

    setToFrom(key, TO, FROM);

    if (key == 'E')
        SUBJ[0] = '\0';  //we don't have subject yet
    else {
        const char *s = stripre(mm.letterList->getSubject());
        int len = strlen(s);

        int limit = mm.areaList->maxSubLen() * (mm.areaList->encoding() == TextUTF8 ? 4 : 1);
        bool useRe = (inet || mm.resourceObject->getInt(ReOnReplies)) && ((len + 4) <= limit);
        std::string subject = (useRe ? "Re: " : "") + std::string(s);
        copyHeader(SUBJ, subject.c_str(), limit, mm.areaList->encoding() == TextUTF8);
    }

    privat = (key == 'E') ? false : mm.letterList->getPrivate();

    if (!EnterHeader(FROM, TO, SUBJ, privat)) {
        NM.isSet = false;
        delete[] To;
        To = 0;
        ui->areas.Select();
        ui->redraw();
        return;
    }

    // Don't use refnum if posting in different area:

    replyto_num = ((key == 'E') || (key == 'N') || (replyto_area !=
        mm.letterList->getAreaID())) ? 0 : mm.letterList->getMsgNum();

    orig_id = replyto_num ? mm.letterList->getMsgID() : 0;

    // BODY

    char *reply_filename = mytmpnam();
    if (utf8Draft && key == 'E') writeDraft(reply_filename, "");

    // Quote the old text

    if (key != 'E') {
        reply = fopen(reply_filename, "wt");
        QuoteText(reply);
        fclose(reply);
        if (utf8Draft) {
            std::string draft;
            if (readDraft(reply_filename, draft))
                writeDraft(reply_filename, sourceUtf8 ? textcodec::clean(draft) :
                    textcodec::to_utf8(draft, isoConsole ? TextLatin1 : TextCP437));
        }
    }
    // Edit the reply

    std::string beforeEditing;
    readDraft(reply_filename, beforeEditing);
    if (edit(reply_filename, utf8Draft)) {
        ui->redraw();
        draftError("Editor failed", reply_filename);
        delete[] reply_filename;
        return;
    }
    ui->areas.Select();
    ui->redraw();

    // Check if modified

    std::string afterEditing;
    readDraft(reply_filename, afterEditing);
    if (afterEditing == beforeEditing)
        if (ui->WarningWindow("Cancel this letter?")) {
            remove(reply_filename);
            ui->redraw();
            return;
        }

    reply = fopen(reply_filename, "at");

    // Signature

    bool sigset = false;

    const char *sg = mm.resourceObject->get(sigFile);
    if (sg && *sg) {
        FILE *s = fopen(sg, "rt");
        if (s) {
            int c;
            std::string signature;

            fputs(inet ? "\n-- \n" : "\n", reply);
            while ((c = fgetc(s)) != EOF)
                if (c != '\r')
                    signature += char(c);
            fclose(s);
            signature = draftAsset(signature, utf8Draft);
            fwrite(signature.data(), 1, signature.size(), reply);

            sigset = true;
        }
    }

    // Tagline

    bool useTag = mm.resourceObject->getInt(UseTaglines) &&
                  ui->taglines.NumOfItems() && ui->Tagwin();
    if (useTag)
        fprintf(reply, inet ? (sigset ? "\n%s\n" : "\n-- \n%s\n") :
                "\n... %s\n", draftAsset(ui->taglines.getCurrent(), utf8Draft).c_str());
    else
        if (!inet)
            fprintf(reply, " \n");

    // Tearline (not for Blue Wave -- it does its own)

    if (!inet) {
        const char *tear = mm.areaList->getTear();

        if (tear)
            fprintf(reply, "%s\n", draftAsset(tear, utf8Draft).c_str());
    }

    fclose(reply);

    // Reconvert the text

    mm.areaList->gotoArea(replyto_area);
    replen = reconvert(reply_filename);
    if (replen < 0) { delete[] reply_filename; return; }
    if (key != 'E') {
        int origatt = mm.letterList->getStatus();
        mm.letterList->setStatus(origatt | MS_REPLIED);
        if (!(origatt & MS_REPLIED)) ui->setAnyRead();
    }

    mm.areaList->enterLetter(replyto_area, FROM, news ? "All" : TO,
        SUBJ, orig_id, news ? TO : 0, replyto_num, privat, NM,
        reply_filename, replen);

    delete[] reply_filename;

    NM.isSet = false;
    delete[] To;
    To = 0;

    ui->areas.Select();
    ui->setUnsaved();
    ui->redraw();
}

void LetterWindow::forward_header(FILE *fd, const char *FROM,
    const char *TO, const char *SUBJ, int replyto_area, bool is_reply)
{
    enum {area, date, from, to, subj, items};
    static const char *names[items] = {"ly in", "ly on", "ly by",
                                       "ly to", " subj"};
    char Header[512], *p;
    int j;

    int oldarea = mm.letterList->getAreaID();
    mm.areaList->gotoArea(mm.letterList->getAreaID());

    const char *head[items] = {
        mm.areaList->getDescription(), mm.letterList->getDate(),
        mm.letterList->getFrom(), mm.letterList->getTo(),
        mm.letterList->getSubject()
    };

    const char *org[items] = {
        0, 0, FROM, TO, SUBJ
    };

    bool use[items];

    use[area] = (oldarea != replyto_area);
    use[date] = !is_reply;
    for (j = from; j < items; j++)
        use[j] = !(!strcasecmp(org[j], head[j]));

    ui->areas.Select();

    bool anyused = false;

    for (j = 0; j < items; j++)
        if (use[j]) {
            p = Header + sprintf(Header, "%.511s", head[j]);
            if (((j == from) && mm.areaList->isEmail())
                || ((j == to) && mm.areaList->isReplyArea()))

                netAdd(p);
            letterconv_in(Header);
            fprintf(fd, " * Original%s: %s\n", names[j], Header);
            anyused = true;
        }

    if (anyused)
        fprintf(fd, "\n");
}

void LetterWindow::EditLetter(bool forwarding)
{
    FILE *reply;
    char FROM[4096], TO[4096], SUBJ[4096];
    long siz;
    int replyto_num, replyto_area;
    bool privat, newsflag = false;

    bool is_reply_area = (mm.areaList->getAreaNo() == REPLY_AREA);
    bool sourceUtf8 = mm.letterList->encoding() == TextUTF8;

    NM = mm.letterList->getNetAddr();

    replyto_area = ui->areaMenu();
    if (replyto_area == -1)
        return;

    // The refnum is only good for the original area:

    replyto_num = (replyto_area != mm.letterList->getAreaID()) ?
        0 : mm.letterList->getReplyTo();

    char *msgid = strdupplus(mm.letterList->getMsgID());

    mm.areaList->gotoArea(replyto_area);
    utf8Draft = sourceUtf8 || mm.areaList->encoding() == TextUTF8;

    if (forwarding) {
        if (mm.areaList->isEmail()) {
            ui->areas.Select();
            ui->addressbook();
            mm.areaList->gotoArea(replyto_area);
        } else {
            NM.isSet = false;
            newsflag = mm.areaList->isUsenet();
        }
        setToFrom('E', TO, FROM);
        sprintf(SUBJ, "%.513s", mm.letterList->getSubject());
        privat = false;
    } else {
        const char *newsgrps = mm.letterList->getNewsgrps();
        newsflag = !(!newsgrps);

        copyHeader(FROM, mm.letterList->getFrom(), 2048, mm.areaList->encoding() == TextUTF8);
        sprintf(TO, "%.512s", newsflag ? newsgrps : mm.letterList->getTo());
        sprintf(SUBJ, "%.512s", mm.letterList->getSubject());
        privat = mm.letterList->getPrivate();
    }

    if (!EnterHeader(FROM, TO, SUBJ, privat)) {
        NM.isSet = false;
        ui->areas.Select();
        ui->redraw();
        return;
    }

    DestroyChain();  // current letter's chain reset

    char *reply_filename = mytmpnam();

    reply = fopen(reply_filename, "wt");
    if (forwarding)
        forward_header(reply, FROM, TO, SUBJ, replyto_area, is_reply_area);

    letter_body *msgBody = mm.letterList->getBody();

    while (msgBody) {
        char *body = msgBody->getText();
        int offset = 0;

        letterconv_in(body);

        // Can't use MakeChain here, or it will wrap the text; so:
        // Inspection is a display choice, including when re-editing/forwarding.
        // Preserve the default draft behavior regardless of the X setting.
        while (*body == 1) {
            do {
                body++;
                offset++;
            } while (*body && (*body != '\n'));
            while (*body == '\n') {
                body++;
                offset++;
            }
        }

        if (utf8Draft) {
            std::string segment(body, msgBody->getLength() - offset);
            segment = sourceUtf8 ? textcodec::clean(segment) : textcodec::to_utf8(segment, isoConsole ? TextLatin1 : TextCP437);
            fwrite(segment.data(), 1, segment.size(), reply);
        } else fwrite(body, msgBody->getLength() - offset, 1, reply);

        msgBody = msgBody->next;
    }
    fclose(reply);

    if (edit(reply_filename, utf8Draft)) {
        ui->redraw();
        draftError("Editor failed", reply_filename);
        delete[] reply_filename; delete[] msgid;
        return;
    }
    siz = reconvert(reply_filename);
    if (siz < 0) { delete[] reply_filename; delete[] msgid; return; }

    if (!forwarding)
        mm.areaList->killLetter(mm.letterList->getAreaID(),
                                mm.letterList->getMsgNum());

    mm.areaList->enterLetter(replyto_area, FROM, newsflag ? "All" :
        TO, SUBJ, msgid, newsflag ? TO : 0, replyto_num, privat,
        NM, reply_filename, siz);

    delete[] reply_filename;
    delete[] msgid;

    if (is_reply_area) {
        mm.letterList->rrefresh();
        ui->letters.ResetActive();
    }
    ui->areas.Select();

    NM.isSet = false;

    ui->redraw();
    ui->setUnsaved();
}

bool LetterWindow::SplitLetter(int lines)
{
    static int eachmax = mm.resourceObject->getInt(MaxLines);

    if (!lines) {
        char maxlinesA[55];

        sprintf(maxlinesA, "%d", eachmax);
        if (!ui->savePrompt(
            "Max lines per part? (WARNING: Split is not reversible!)",
            maxlinesA) || !sscanf(maxlinesA, "%d", &eachmax))

            return false;
    }
    int requested = lines ? lines : eachmax;
    if (requested < 20) {
        ui->nonFatalError("Split at less than 20 lines not allowed");
        return false;
    }
    unsigned int maxlines = (unsigned int)requested;

    MakeChain(80, false, true);
    if (NumOfLines <= 0) return false;
    unsigned int orglines = NumOfLines;
    unsigned int parts = (orglines - 1) / maxlines + 1;

    if (parts == 1)
        return false;

    NM = mm.letterList->getNetAddr();

    int replyto_area = mm.letterList->getAreaID();
    int replyto_num = mm.letterList->getReplyTo();

    std::string subject = mm.letterList->getSubject();
    bool unicode = mm.letterList->encoding() == TextUTF8;
    std::vector<SplitReplyPart> prepared;

    unsigned int x = parts;
    unsigned int padsize = 1;
    while (x /= 10)
        padsize++;

    unsigned int clines = 0;
    bool good = true;
    for (unsigned int partno = 1; partno <= parts; partno++) {
        char *reply_filename = mytmpnam();
        SplitReplyPart part;
        part.filename = reply_filename;
        delete[] reply_filename;
        std::ostringstream suffix;
        suffix << " (" << std::setfill('0') << std::setw(padsize) << partno << '/' << parts << ')';
        std::string tail = suffix.str();
        size_t budget = 513 - tail.size();
        part.subject = (unicode ? textcodec::prefix(textcodec::clean(subject), budget) : subject.substr(0, budget)) + tail;
        prepared.push_back(part);
        unsigned int endline = (orglines > maxlines) ? maxlines: orglines;
        long replen = 0;
        FILE *reply = fopen(part.filename.c_str(), "wt");
        if (!reply) { good = false; break; }
        for (unsigned int i = clines; i < (clines + endline); i++) {
            if (linelist[i]->length >= (unsigned long)LONG_MAX ||
                replen > LONG_MAX - (long)linelist[i]->length - 1) {
                good = false;
                break;
            }
            linelist[i]->out(reply);
            replen += linelist[i]->length + 1;
        }
        good = good && !ferror(reply);
        if (fclose(reply)) good = false;
        if (!good) break;
        prepared.back().length = replen;
        clines += endline;
        orglines -= endline;
    }
    if (!good) {
        for (size_t i = 0; i < prepared.size(); ++i) remove(prepared[i].filename.c_str());
        NM.isSet = false;
        ui->nonFatalError("Could not prepare split files; original reply retained");
        return false;
    }

    char *from = strdupplus(mm.letterList->getFrom());
    char *to = strdupplus(mm.letterList->getTo());
    char *msgid = replyto_num ? strdupplus(mm.letterList->getMsgID()) : 0;
    char *newsgrps = strdupplus(mm.letterList->getNewsgrps());
    bool privat = mm.letterList->getPrivate();
    mm.areaList->killLetter(replyto_area, mm.letterList->getMsgNum());
    for (size_t i = 0; i < prepared.size(); ++i)
        mm.areaList->enterLetter(replyto_area, from, to, prepared[i].subject.c_str(), msgid,
            newsgrps, replyto_num, privat, NM, prepared[i].filename.c_str(), prepared[i].length);
    delete[] newsgrps;
    delete[] msgid;
    delete[] to;
    delete[] from;

    NM.isSet = false;

    mm.letterList->rrefresh();

    if (!lines) {
        ui->letters.ResetActive();
        ui->areas.Select();
        ui->setUnsaved();
    }
    return true;
}

void LetterWindow::GetTagline()
{
    ui->taglines.EnterTagline(tagline1);
    ReDraw();
}

bool LetterWindow::EditOriginal()
{
    int old_area = mm.letterList->getAreaID();
    long old_mnum = mm.letterList->getMsgNum();
    int orig_area = mm.areaList->getAreaNo();
    int orig_mnum = mm.letterList->getCurrent();
    int oldPos = position;
    position = 0;

    letter_list *old_list = mm.letterList;
    mm.areaList->gotoArea(REPLY_AREA);
    mm.areaList->getLetterList();
    ui->areas.ResetActive();

    bool found = mm.letterList->findReply(old_area, old_mnum);

    if (found && ui->WarningWindow("A reply exists. Re-edit it?"))
        EditLetter(false);
    else
        found = false;

    position = oldPos;
    delete mm.letterList;
    mm.letterList = old_list;
    mm.areaList->gotoArea(orig_area);
    ui->areas.ResetActive();
    mm.letterList->gotoLetter(orig_mnum);
    ui->letters.ResetActive();

    return found;
}

void LetterWindow::SplitAll(int lines)
{
    letter_list *old_list = 0;
    statetype state = ui->active();
    bool list_is_active = (state == letter) || (state == letterlist);

    ui->areas.Select();
    int orig_area = mm.areaList->getAreaNo();

    bool is_reply_area = (orig_area == REPLY_AREA) && list_is_active;

    if (!is_reply_area) {
        if (list_is_active)
            old_list = mm.letterList;

        mm.areaList->gotoArea(REPLY_AREA);
        mm.areaList->getLetterList();
        ui->areas.ResetActive();
    }

    bool anysplit = false;
    int last = mm.letterList->noOfActive();
    for (int i = 0; i < last; i++) {
        mm.letterList->gotoActive(i);
        if (SplitLetter(lines)) {
            i--;
            last--;
            anysplit = true;
        }
    }

    if (is_reply_area)
        ui->letters.ResetActive();
    else {
        delete mm.letterList;
        if (list_is_active)
            mm.letterList = old_list;
    }
    mm.areaList->gotoArea(orig_area);
    ui->areas.ResetActive();

    if ((state == letter) && !is_reply_area)
        MakeChain(COLS);

    if (anysplit)
        ui->nonFatalError("Some replies were split");
}
