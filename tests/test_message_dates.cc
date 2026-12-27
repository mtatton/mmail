#include "../mmail/misc.h"
#include <assert.h>
#include <stdio.h>

int main()
{
    assert(messageDate("12-31-24 23:59") < messageDate("01-01-25 00:00"));
    assert(messageDate("10-16-26 10:29") == messageDate("16 Oct 26  10:29:00"));
    assert(messageDate("Oct 16 2026  10:29") == messageDate("2026-10-16 10:29"));
    assert(messageDate("Fri, 16 Oct 2026 12:29:00 +0200") == messageDate("16 Oct 2026 10:29 GMT"));
    assert(messageDate("16 Oct 2026 08:29 -0200") == messageDate("16 Oct 2026 10:29 UTC"));
    assert(messageDate("16 Oct 2026 10:29:00 +0000 (UTC)") == messageDate("16 Oct 2026 10:29Z"));
    assert(messageDate("01-01-69 00:00") > messageDate("01-01-70 00:00"));
    assert(messageDate("02-29-00 12:34") && !messageDate("02-29-01 12:34"));
    assert(messageDate("02-29-2000 12:34") && !messageDate("02-29-1900 12:34"));
    assert(messageDate("01-01-2040 00:00") > messageDate("12-31-2039 23:59"));
    assert(messageDate("12-31-9999 23:59:59") > messageDate("01-01-1601 00:00"));
    const char *invalid[] = {0, "", "bad date", "00-01-26 10:00", "13-01-26 10:00",
        "01-32-26 10:00", "04-31-26 10:00", "01-01-26 24:00", "01-01-26 00:60",
        "01-01-26 00:00:60", "01-01-26 00:00junk", "01-01-26 00:00 +2500",
        "01-01-26 00:00 +0060", "01-01-26 00:00 +00", "16 Xxx 2026 10:00"};
    for (unsigned n = 0; n < sizeof(invalid)/sizeof(*invalid); ++n) assert(!messageDate(invalid[n]));
    puts("PASS portable message dates");
    return 0;
}
