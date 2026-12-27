/* Independent ANSI canvas expectations and a cell-dump oracle for UI tests. */
#include "../mmail/ans.h"
#include <assert.h>
#include <fstream>
#include <iostream>
#include <iterator>
#include <locale.h>
#include <stdlib.h>

static std::string hex(const std::string &s)
{
    static const char digits[]="0123456789abcdef";
    std::string out;
    for(size_t i=0;i<s.size();++i){unsigned char c=s[i];out+=digits[c>>4];out+=digits[c&15];}
    return out;
}
int main(int argc,char **argv)
{
    setlocale(LC_ALL,"");
    if(argc>=2) {
        std::ifstream f(argv[1],std::ios::binary);
        if(!f)return 2;
        std::string bytes((std::istreambuf_iterator<char>(f)),std::istreambuf_iterator<char>());
        ans::Options options;
        if(argc>3)options.columns=atoi(argv[3]);
        if(argc>4)options.narrowWide=atoi(argv[4])!=0;
        ans::Document d=ans::render(bytes,argc>2 && std::string(argv[2])=="utf8"?TextUTF8:TextCP437,options);
        std::cout<<d.columns<<'\t'<<d.rows.size()<<'\t'<<d.truncated<<'\n';
        for(size_t y=0;y<d.rows.size();++y)for(size_t x=0;x<d.rows[y].size();++x){
            const ans::Cell &c=d.rows[y][x];const ans::Style &s=c.style;
            std::cout<<y<<'\t'<<x<<'\t'<<int(s.foreground)<<'\t'<<int(s.background)<<'\t'
                <<(s.bold+2*s.dim+4*s.blink+8*s.reverse)<<'\t'<<hex(c.glyph)<<'\n';
        }
        return d.truncated?3:0;
    }
    assert(ans::detected("\033[31mred"));assert(!ans::detected("[ANSI] Title"));
    ans::Document d=ans::render("\033[31;44mA\033[mB",TextCP437);
    assert(d.line(0)=="AB" && d.rows[0][0].style.foreground==1 && d.rows[0][0].style.background==4);
    assert(d.rows[0][1].style==ans::Style());
    d=ans::render("abcdef\033[3DZ\033[s\033[2;2HQ\033[u!",TextCP437);
    assert(d.line(0)=="abcZ!f" && d.line(1)==" Q");
    d=ans::render("abcdef\r\033[3C\033[K",TextCP437);
    assert(d.line(0).substr(0,6)=="abc   ");
    d=ans::render("hello\033[2JQ",TextCP437);
    assert(d.line(0)=="     Q");
    ans::Options o;o.columns=4;
    d=ans::render("1234\r\nABCD\nZ",TextCP437,o);
    assert(d.rows.size()==3 && d.line(0)=="1234" && d.line(1)=="ABCD" && d.line(2)=="Z");
    d=ans::render("12345",TextCP437,o);assert(d.line(0)=="1234"&&d.line(1)=="5");
    d=ans::render("\033[?7l1234\tX",TextCP437,o);assert(d.rows.size()==1&&d.line(0)=="123X");
    d=ans::render("\033[91;104mX\033[22mY\033[39;49mZ",TextCP437);
    assert(d.rows[0][0].style.foreground==9&&d.rows[0][0].style.background==12);
    assert(d.rows[0][1].style.foreground==9&&d.rows[0][2].style==ans::Style());
    d=ans::render("\033[1;255;85;85tR\033[0;0;0;170tB",TextCP437);
    assert(d.rows[0][0].style.foreground==9&&d.rows[0][1].style.background==4);
    d=ans::render("\033[38;2;0;170;0mG\033[48;5;21mB",TextCP437);
    assert(d.rows[0][0].style.foreground==2&&d.rows[0][1].style.background==4);
    d=ans::render(std::string("\xda\xc4\xbf\xb0\xdb",5),TextCP437);
    assert(d.line(0)=="┌─┐░█");
    d=ans::render("\004\005\024\036",TextCP437);assert(d.line(0)=="♦♣¶▲");
    d=ans::render("Příliš žluťoulinkatý kůň úpěl ďábelské ódy.",TextUTF8);
    assert(d.line(0)=="Příliš žluťoulinkatý kůň úpěl ďábelské ódy.");
    d=ans::render("e\xcc\x81界X\r \033[1CZ",TextUTF8);
    assert(d.rows[0][0].glyph==" "&&d.rows[0][1].glyph==" "&&d.rows[0][2].glyph=="Z");
    d=ans::render("A\033]0;untrusted title\aB\033Pignored\033\\C\033[31",TextCP437);
    assert(d.line(0)=="ABC");
    std::vector<bool> literal(7,true);
    d=ans::render("[31mABC",TextCP437,ans::Options(),literal);
    assert(d.line(0)=="[31mABC"&&d.rows[0][0].technical);
    o.maxCells=3;d=ans::render("abcde",TextCP437,o);assert(d.truncated&&d.line(0)=="abc");
    o=ans::Options();o.maxRows=3;d=ans::render("\033[999999999999999B!",TextCP437,o);assert(d.truncated);
    std::string sauce(128,0);sauce.replace(0,7,"SAUCE00");sauce[90]=4;sauce[94]=1;sauce[96]=2;
    d=ans::render("ABCD"+sauce,TextCP437);assert(d.columns==2&&d.line(0)=="AB"&&d.line(1)=="CD");
    d=ans::render("Text SAUCE00 is not a trailer",TextCP437);assert(d.columns==80&&d.line(0)=="Text SAUCE00 is not a trailer");
    std::cout<<"ANSI independent cursor, palette, Unicode, malformed-input and bounds checks passed\n";
}
