MultiMail 0.51.1-utf8
====================

What's New in version 0.51.1-utf8?
----------------------------------

This local version adds optional UTF-8 QWK conferences for Linux and Windows.
ANSI conference messages now display graphics automatically. **F4** switches
the current conference between automatic ANSI and plain text for this session;
**[** and **]** pan artwork on narrow screens. **V** opens the dedicated viewer.
See [ANSI.md](ANSI.md) for configuration, the pyans algorithm reference and
the real BBS_ADS validation campaign.
Press **Ctrl+U** to toggle the current conference for this session, including
reading and replies. See [UTF8.md](UTF8.md) for configuration, Vim setup,
terminal restoration, builds, tests and the SQLite worklist.
On REPLY (Letters written by you), Ctrl+U switches the reply destination, or
lets you choose a conference when queued replies have several destinations.

Lists default to **All**: all conferences and both read and unread messages.
Messages appear newest first by their header date/time; conferences appear by
their latest message, with REPLY and personal collections grouped at the top.
**Home** selects the first visible row and **End** the last visible row.
Inside an open message, End still scrolls to the bottom of its text.
In the normal message reader, **Left/Right** open the previous/next visible
message. Left on the first message or Right on the last returns to the message
list with that message selected, as does **Esc**. In a single-message list,
either arrow returns to the list.
These reader keys work with either `UseLynxNav` setting, including automatic
ANSI graphics. The dedicated **V** viewer keeps its existing navigation.
The defaults are `AreaMode: All`, `LetterMode: All`, `AreaSort: Latest`, and
`LetterSort: Newest`. Use `AreaSort: Packet` for the original conference order;
the existing message sort modes and the **L** view filters remain available.

 * Blinking in the ANSI viewer, with PDCurses
 * Resizable under Windows
 * Workaround for some corrupt QWK packets
 * Fixes for compatibility with modern compilers

See the [HISTORY](HISTORY.md) file for other changes. See
[INSTALL](INSTALL.md) for the installation procedure, and the man page
(mm.1) for information on usage.

For the local C/C++ source vector database and a review of the supplied
development tools, see [tools/README.md](tools/README.md).


What is MultiMail?
------------------

MultiMail is an offline mail packet reader for Unix/Linux, MS-DOS, OS/2,
Windows, macOS, and other systems, using a curses-based interface. It
supports the Blue Wave, QWK, OMEN, SOUP and OPX formats.

MultiMail is free, open source software, distributed under the GNU
General Public License.

You can get the latest version at:

 http://wmcbrine.com/mmail/


Credits
-------

MultiMail was originally developed under Linux by Kolossvary Tamas and
Toth Istvan. John Zero was the maintainer for versions 0.2 through 0.6;
since version 0.7, the maintainer is William McBrine <wmcbrine@gmail.com>.

Additional code has been contributed by Peter Krefting, Mark D. Rejhon,
Ingo Brueckl, Robert Vukovic, and Frederic Cambus.

Bug reports and suggestions are noted in the [HISTORY](HISTORY.md) file.
