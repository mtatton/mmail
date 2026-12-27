/* ANSI canvas algorithm adapted from PYANS by nobody (2022).
 * Reference SHA256: 89e90ddb37a0d65928c25d44c8f56b20cdb5622460fa7851ba66ded9062a4639.
 * Independent C++ implementation with bounded cursor operations, UTF-8,
 * saved positions and terminal-independent styles. GPL-3.0-or-later. */
#include "ans.h"
#include <algorithm>
#include <stdlib.h>

namespace ans {
bool Style::operator==(const Style &s) const
{
    return foreground == s.foreground && background == s.background && bold == s.bold &&
        dim == s.dim && blink == s.blink && reverse == s.reverse;
}

std::string Document::line(size_t n) const
{
    std::string result;
    if (n < rows.size()) for (size_t x=0; x<rows[n].size(); ++x) result += rows[n][x].glyph;
    return result;
}

bool detected(const std::string &s)
{
    for (size_t p=0; p+2<s.size(); ++p) if ((s[p]==27 || s[p]=='`') && s[p+1]=='[') {
        size_t end=p+2;
        while (end<s.size() && end-p<256 && s[end]>=0x20 && s[end]<=0x3f) ++end;
        if (end<s.size() && s[end]>='@' && s[end]<='~') return true;
    }
    return false;
}

namespace {
const unsigned short pcControls[32]={0,0x263a,0x263b,0x2665,0x2666,0x2663,0x2660,0x2022,
    0x25d8,0x25cb,0x25d9,0x2642,0x2640,0x266a,0x266b,0x263c,
    0x25ba,0x25c4,0x2195,0x203c,0x00b6,0x00a7,0x25ac,0x21a8,
    0x2191,0x2193,0x2192,0x2190,0x221f,0x2194,0x25b2,0x25bc};
const int rgb[16][3] = {
    {0,0,0},{170,0,0},{0,170,0},{170,85,0},{0,0,170},{170,0,170},{0,170,170},{170,170,170},
    {85,85,85},{255,85,85},{85,255,85},{255,255,85},{85,85,255},{255,85,255},{85,255,255},{255,255,255}
};
int nearest(int r, int g, int b)
{
    int best=0, distance=1000000;
    for (int i=0; i<16; ++i) {
        int dr=r-rgb[i][0], dg=g-rgb[i][1], db=b-rgb[i][2];
        int d=dr*dr+dg*dg+db*db;
        if (d<distance) { distance=d; best=i; }
    }
    return best;
}
int indexed(int n)
{
    if (n<16) return n;
    if (n>=232) return nearest(8+(n-232)*10,8+(n-232)*10,8+(n-232)*10);
    n-=16;
    const int levels[6]={0,95,135,175,215,255};
    return nearest(levels[n/36],levels[(n/6)%6],levels[n%6]);
}
class Canvas {
 public:
    Document doc;
    Options options;
    Style style;
    int x,y,sx,sy;
    bool wrap, pending;
    size_t allocated;
    Canvas(const Options &o) : options(o), x(0),y(0),sx(0),sy(0),wrap(true),pending(false),allocated(0) {
        doc.columns=std::max(1,std::min(512,o.columns));
        options.maxRows=std::max(1,std::min(10000,o.maxRows));
        doc.rows.resize(1);
    }
    bool row(int n) {
        if (n<0 || n>=options.maxRows) { doc.truncated=true; return false; }
        if ((size_t)n>=doc.rows.size()) doc.rows.resize(n+1);
        return true;
    }
    bool cells(int n) {
        if (!row(y)) return false;
        size_t old=doc.rows[y].size();
        if (n<0 || n>doc.columns || (n>(int)old && allocated+size_t(n)-old>options.maxCells)) {
            doc.truncated=true; return false;
        }
        if (n>(int)old) { doc.rows[y].resize(n); allocated+=size_t(n)-old; }
        return true;
    }
    void clamp() {
        x=std::max(0,std::min(doc.columns-1,x));
        if (y>=options.maxRows) { y=options.maxRows-1; doc.truncated=true; }
        y=std::max(0,y); pending=false;
    }
    void erase(int from, int to) {
        if (!cells(to)) return;
        for (int c=from;c<to;++c) { doc.rows[y][c]=Cell();doc.rows[y][c].style=style; }
    }
    void clearGlyph(int col) {
        std::vector<Cell> &r=doc.rows[y];
        if (col<0 || col>=(int)r.size()) return;
        int lead=col;
        while (lead && r[lead].glyph.empty()) --lead;
        int end=lead+1;
        while (end<(int)r.size() && r[end].glyph.empty()) ++end;
        for (int i=lead;i<end;++i) { r[i]=Cell();r[i].style=style; }
    }
    void put(unsigned long c, bool technical) {
        int w=textcodec::cellwidth(c);
        if (options.narrowWide && c<=0xffff && w==2) w=1;
        if (!w) {
            if (!row(y)) return;
            int previous=pending ? doc.columns-1 : x-1;
            if (previous>=0 && previous<(int)doc.rows[y].size()) {
                while (previous && doc.rows[y][previous].glyph.empty()) --previous;
                doc.rows[y][previous].glyph+=textcodec::encode(c);
            }
            return;
        }
        if (pending || x+w>doc.columns) {
            if (wrap) { ++y;x=0; }
            pending=false;
        }
        if (w>doc.columns || x+w>doc.columns || !cells(x+w)) return;
        clearGlyph(x);
        if (w==2) clearGlyph(x+1);
        Cell &cell=doc.rows[y][x];cell.glyph=textcodec::encode(c);cell.style=style;cell.technical=technical;
        if (w==2) { doc.rows[y][x+1]=cell;doc.rows[y][x+1].glyph.clear(); }
        x+=w;
        if (x==doc.columns) { x=doc.columns-1;pending=wrap; }
    }
    void sgr(const std::vector<int> &v) {
        for (size_t i=0;i<v.size();++i) {
            int n=v[i];
            if (!n) style=Style();
            else if (n==1) style.bold=true;
            else if (n==2) style.dim=true;
            else if (n==22) style.bold=style.dim=false;
            else if (n==5) style.blink=true;
            else if (n==25) style.blink=false;
            else if (n==7) style.reverse=true;
            else if (n==27) style.reverse=false;
            else if (n==39) style.foreground=7;
            else if (n==49) style.background=0;
            else if (n>=30 && n<=37) style.foreground=n-30;
            else if (n>=40 && n<=47) style.background=n-40;
            else if (n>=90 && n<=97) style.foreground=n-90+8;
            else if (n>=100 && n<=107) style.background=n-100+8;
            else if (n==38 || n==48) {
                int color=-1;
                if (i+2<v.size() && v[i+1]==5) { color=indexed(std::min(255,v[i+2]));i+=2; }
                else if (i+4<v.size() && v[i+1]==2) { color=nearest(std::min(255,v[i+2]),std::min(255,v[i+3]),std::min(255,v[i+4]));i+=4; }
                else { i=v.size(); }
                if (color>=0) { if (n==38) style.foreground=color;else style.background=color; }
            }
        }
    }
    void command(char c,const std::vector<int> &v,bool priv,bool intermediate) {
        int n=v[0]?v[0]:1;
        if (priv) { if ((c=='h'||c=='l') && v[0]==7) { wrap=c=='h';pending=false; } return; }
        if (intermediate) return;
        switch (c) {
        case 'A':y-=n;break;case 'B':y+=n;break;case 'C':x+=n;break;case 'D':x-=n;break;
        case 'E':y+=n;x=0;break;case 'F':y-=n;x=0;break;case 'G':x=n-1;break;
        case 'H':case 'f':y=n-1;x=v.size()>1&&v[1]?v[1]-1:0;break;
        case 's':sx=x;sy=y;return;case 'u':x=sx;y=sy;break;
        case 'm':sgr(v);return;
        case 't':if (v.size()==4 && v[0]<=1) {
            int color=nearest(std::min(255,v[1]),std::min(255,v[2]),std::min(255,v[3]));
            if (v[0]) style.foreground=color;else style.background=color;
            } return;
        case 'K':if(v[0]==0)erase(x,doc.columns);else if(v[0]==1)erase(0,x+1);else if(v[0]==2)erase(0,doc.columns);return;
        case 'J': {
            int old=y;
            if (v[0]==2 || v[0]==3) {
                doc.rows.clear();doc.rows.resize(1);allocated=0;
                // ANSI clear does not move the cursor.
            } else if (v[0]==0) {
                erase(x,doc.columns);
                for (size_t r=y+1;r<doc.rows.size();++r) { allocated-=doc.rows[r].size();doc.rows[r].clear(); }
            } else if (v[0]==1) {
                erase(0,x+1);
                for (int r=0;r<old;++r) { y=r;erase(0,doc.columns); }y=old;
            }
            return;
        }
        default:return;
        }
        clamp();
    }
};
}

Document render(const std::string &input,TextEncoding encoding,const Options &options,const std::vector<bool> &literal)
{
    Options opt=options;
    size_t limit=input.size();
    // A real terminal SAUCE00 record only; mentions in QWK bodies are text.
    if (limit>=128 && input.compare(limit-128,7,"SAUCE00")==0) {
        size_t at=limit-128;
        unsigned int width=(unsigned char)input[at+96]+((unsigned char)input[at+97]<<8);
        unsigned int size=0;
        for(int i=3;i>=0;--i) size=(size<<8)+(unsigned char)input[at+90+i];
        if ((unsigned char)input[at+94]==1 && width && width<=512 && size<=at) {
            opt.columns=width;limit=size;
        }
    }
    Canvas c(opt);
    for (size_t p=0;p<limit && !c.doc.truncated;) {
        bool technical=p<literal.size()&&literal[p];
        unsigned char b=input[p];
        if (!technical && (b==27 || (b=='`'&&p+1<limit&&input[p+1]=='['))) {
            ++p;
            if (p<limit && input[p]=='[') {
                ++p;std::vector<int> values(1,0);bool priv=false,intermediate=false;size_t count=0;
                for (;p<limit && count<256;++p,++count) {
                    unsigned char ch=input[p];
                    if (ch>='@'&&ch<='~') { c.command(ch,values,priv,intermediate);++p;break; }
                    if (ch>='0'&&ch<='9') values.back()=std::min(10000,values.back()*10+ch-'0');
                    else if(ch==';') { if(values.size()<32)values.push_back(0);else intermediate=true; }
                    else if(ch=='?'||ch=='='||ch=='>'||ch==':')priv=true;
                    else if(ch>=0x20&&ch<=0x2f)intermediate=true;
                    else break;
                }
                // Discard the rest of an overlong sequence without showing it.
                if(count==256)while(p<limit){unsigned char ch=input[p++];if(ch>='@'&&ch<='~')break;}
            } else if(p<limit && (input[p]==']'||input[p]=='P'||input[p]=='_'||input[p]=='^')) {
                ++p;
                while(p<limit) {
                    if(input[p++]=='\a')break;
                    if(p>=2&&input[p-2]==27&&input[p-1]=='\\')break;
                }
            } else if (p<limit) { if(input[p]=='7'){c.sx=c.x;c.sy=c.y;}else if(input[p]=='8'){c.x=c.sx;c.y=c.sy;c.clamp();}++p; }
            continue;
        }
        ++p;
        if (b=='\n') { ++c.y;c.x=0;c.pending=false;c.row(c.y); }
        else if (b=='\r') { c.x=0;c.pending=false; }
        else if (b=='\t') { if(c.pending){++c.y;c.x=0;c.pending=false;}int spaces=std::min(c.doc.columns,((c.x/8)+1)*8)-c.x;while(spaces-- && !c.doc.truncated)c.put(' ',technical); }
        else if (b==8) { if(c.pending)c.pending=false;else if(c.x)--c.x; }
        else if (b==12&&!technical) { c.doc.rows.clear();c.doc.rows.resize(1);c.allocated=0;c.x=c.y=0;c.pending=false; }
        else if (encoding==TextCP437 && b && b<32 && b!=7 && b!=26) c.put(pcControls[b],technical);
        else if (encoding==TextCP437 && b==127) c.put(0x2302,technical);
        else if (b>=32 && b!=127) {
            unsigned long cp=b;
            if(encoding==TextUTF8){--p;cp=textcodec::next(input,p);}
            else cp=textcodec::byte_to_unicode(b,encoding);
            c.put(cp,technical);
        }
    }
    return c.doc;
}
}
