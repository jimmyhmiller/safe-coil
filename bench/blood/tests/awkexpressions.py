"""Deterministic AWK language and arithmetic cases for the cawk runner."""

import math
import random


# The 24 families cycle in order. Keep one PRNG per seed so any discrepancy
# can be reproduced without generating the earlier programs.
def generate(seed, remainder="native"):
    rng = random.Random(seed + 195791)
    choose = rng.choice
    number_in = rng.randrange
    mode = seed % 24
    atoms = [
        "", "a", "b", "ABC", "aB3", "aaab", "abb", "A_bc", "a6B1", "x", "y", "z",
        " ", "\t", "  T", "f ", "", "é", "中", "β", "。", "Å", "ß", "-", "12.4",
        "3", "-5", "-008", "01", "0", "+0", "-0", "-0.0", "3.1e2", "0010", "2",
        "1.5", "42k", "2e-4", "3e+5", "e5", "4.e+2", "10000000000000001234",
        "1.2e-25", ".5", "+.05", "-.1", "0.3", "4a", "1.5.1",
    ]
    sep = choose([" ", ",", ":", "\t", " ", " "])
    data = "\n".join(sep.join(choose(atoms) for _ in range(number_in(1, 8)))
                     for _ in range(number_in(3, 13))) + choose(["\n", "", "\n"])

    def field():
        return "$" + str(number_in(0, 9))

    def number():
        return choose(["0", "1", "2", "-3", "5.0", ".2", "1e7", "-3e-5", "1.2345",
                       "-0", "3.14159", "3.0002", "-1.5"])

    def text():
        return '"' + choose(atoms) + '"'

    def value():
        return choose([field(), text(), number(), "x", "y", "z", "NR", "FNR"])

    def relation():
        return choose(["==", "!=", "<", "<=", ">", ">="])

    def regex():
        pattern = choose([
            "a+", "[ab]", "a", "[0-9]+", "x?", "ab*", "^.", ".*", "[[:alpha:]]",
            "[[:digit:]]+", "a.?b", "a?$", "^", "$", "x?y", " ", "[[:space:]]+",
            "b|é", "(.)", "[[:upper:]]", "[A-Z0-9]+", "x*", "β", "é+",
        ])
        return f"/{pattern}/"

    def expression(depth=0):
        if depth == 3 or number_in(4) == 0:
            return value()
        kind = number_in(11)
        if kind < 4:
            left = expression(depth + 1)
            op = choose(["+", "-", "*"])
            return f"({left} {op} {expression(depth + 1)})"
        if kind in (4, 5):
            numerator = expression(depth + 1)
            divisor = number_in(1, 10)
            if kind == 4:
                return f"({numerator} / {divisor})"
            if remainder == "probe":
                return f"check_rem({numerator},{divisor})"
            if remainder == "rounded":
                # These generated expressions have no side effects.
                return f"(({numerator}) - int(({numerator})/{divisor})*{divisor})"
            return f"({numerator} % {divisor})"
        if kind == 6:
            return f"({expression(depth + 1)} {relation()} {expression(depth + 1)})"
        if kind == 7:
            return f"({expression(depth + 1)} ? {value()} : {value()})"
        if kind == 8:
            func = choose(["length", "int", "toupper", "tolower"])
            return f"{func}({expression(depth + 1)})"
        if kind == 9:
            return f'({expression(depth + 1)} "@" {expression(depth + 1)})'
        op = choose(["!", "-", "+"])
        return f"({op} {expression(depth + 1)})"

    def conversion():
        flags = choose(["+", "0", "-", "#", " ", "+0", "#0", "-#", ""])
        width = number_in(1, 17)
        precision = choose(["", ".0", ".1", ".3", ".8", ".16", ".22"])
        return f"%{flags}{width}{precision}{choose('deEFfxXaAgGoisu')}|"

    if mode == 0:
        src = "{x=NF;y=" + number() + ";z=" + value() + ";print "
        src += ",".join(expression() for _ in range(8)) + "}"
        if remainder == "probe":
            src = (r'function check_rem(a,d,r){r=a%d; printf "__rem__ %.17g %.17g %.17g\n",'
                   r'a+0,d,r;return r}' + src)
    elif mode == 1:
        conv = choose(['"%.2g"', '"prefix%.3f"', '"β%.2f"', '"%g"', '"%08d"'])
        out = choose(['"%.0f"', '"%.2g"', '"%.8e"', '"α%g"'])
        src = (f'BEGIN{{CONVFMT={conv}; OFMT={out};x={number()}}} '
               f'{{z=({field()}+0.1); y=length(z); x += z}} END{{print x,z,y,"-" x, length(x)}}')
    elif mode == 2:
        src = (f'BEGIN{{OFS=":"}} {{{field()}={value()};{field()}={value()}; '
               f'NF={number_in(0, 10)};x=$0;{field()}++;print $0,NF,x,$1,$NF}}')
    elif mode == 3:
        fs = choose(['":"', '","', '" "', '""', '"[A-Za-z]+"'])
        src = f'BEGIN{{OFS=":"}} {{x=$0;FS={fs};print NF,$1,$NF; $0=x;print NF,$1,$NF}}'
    elif mode == 4:
        src = '{s=$0;print split(s,a,' + regex() + ');for(j=1;j<=length(a);j++)print "[" a[j] "]"}'
    elif mode == 5:
        replacement = choose(['"X"', '"Y"', '"β"', '"(&)"', '"[&]"', '"&x&"', r'"\\&"', '""', '"abc"'])
        func = choose(["sub", "gsub"])
        src = f'{{s=$0;n={func}({regex()},{replacement},s); print n,s}}'
    elif mode == 6:
        src = (f'function select(a,b){{return a{relation()}b ? {choose(["a:b", "b:a"])}}} '
               'function gather(z,a){a=z+1;x+=a;y=z} '
               f'{{z=select({field()},{field()});gather(z);len=length(z)}}END{{print x,y,z,len}}')
    elif mode == 7:
        src = ('function place(a,i,v){a[i]=v}function at(a,k){return a[k]}'
               f'{{place(tab,NR,{value()}); print at(tab,NR),length(tab);delete tab[NR-2]}}'
               'END{print length(tab),tab[1],tab[NR]}')
    elif mode == 8:
        src = (f'BEGIN{{n={number_in(2, 30)}; x={number()};ifactor={number()};'
               f'for(i={number_in(0, 4)};i<n;i+={number_in(1, 4)}){{x+=i*ifactor}}print x,i}}')
    elif mode == 9:
        src = (f'BEGIN{{n={number_in(2, 30)};x={number()};y={number()};'
               f'for(i=0;i<n;i++){{z=x;x=x*y+i/3;y=0.4*z-x;if(x*x+y*y>{number_in(1, 1000)}) break}}'
               r'printf "%.17g %.17g %.17g %d\n",x,y,z,i}')
    elif mode == 10:
        src = (f'BEGIN{{x={text()};y={text()}}} {{if({value()}{relation()}{value()})'
               f'{{z={value()};x+=length(z)}}else{{z={value()};y-=length(z)}}}} END{{print x,y,z}}')
    elif mode == 11:
        src = (f'{{key={field()}; n[key]++;s[key]+={field()};ks[NR]=key}}'
               'END{for(i=1;i<=NR;i++)print ks[i],n[ks[i]],s[ks[i]]}')
    elif mode == 12:
        target = field()
        parts = [f'substr({value()},{number_in(-4, 10)},{number_in(-5, 12)})' for _ in range(5)]
        src = '{x=NR;y=NF;z=' + target + ';print ' + ",".join(parts) + '}'
    elif mode == 13:
        parts = [f'index({value()},{value()})' for _ in range(5)]
        src = '{s=$0;x=NR;y=NF;print ' + ",".join(parts) + '}'
    elif mode == 14:
        fmt = ''.join(conversion() for _ in range(number_in(1, 7)))
        src = '{printf "' + fmt + '\\n",' + ','.join(field() for _ in range(fmt.count("%"))) + "}"
    elif mode == 15:
        def decimal():
            sign = choose(["", "-", "+"])
            mantissa = f"{number_in(0, 99999999999)}.{number_in(0, 1_000_000):06d}"
            return f'{sign}{mantissa}e{choose(["", "-", "+"])}{number_in(0, 290)}'

        numbers = [decimal() for _ in range(6)]
        verbs = ["%.17g", "%.22f", "%g", "%.0e", "%.8e", "%#16.5f", "%a", "%.7a", "%d", "%u", "%#x"]
        fmt = ' '.join(choose(verbs) for _ in range(6))
        src = 'BEGIN{printf "' + fmt + '\\n",' + ','.join(numbers) + "}"
    elif mode == 16:
        src = f'{{x={field()}; y={field()}; z={field()}; print '
        src += ','.join(f'({value()}{relation()}{value()})' for _ in range(9)) + '}'
    elif mode == 17:
        first = choose(['":"', '" "', '";"', '"[[:digit:]]+"', r'"[\t\n]+"', '"β"', '"é"', '""'])
        second = choose(['","', '":"', '"a+"', r'"\n"', '""'])
        src = f'BEGIN{{RS={first}}}{{print NR,NF,$1,$NF;RS={second}}}'
    elif mode == 18:
        src = (f'BEGIN{{n={number_in(2, 12)};for(i=0;i<n;i++){{j=i;while(j>0)'
               '{j--;if(j%3==0)continue;if(j==4)break;x+=j}}print x,i,j}')
    elif mode == 19:
        src = (f'{{x={field()};a[NR,{field()}]=x;print ((NR,{field()}) in a),length(a);'
               f'delete a[NR,{field()}];print length(a)}}')
    elif mode == 20:
        src = (f'function fx(v){{return v+{number()}}}function gx(v,y){{return fx(v)-fx(y)}} '
               f'{{x={field()}; y={field()};z += gx(x,y)}}END{{print x,y,z,NR,FNR,$0}}')
    elif mode == 21:
        src = f'{{x={field()};y={field()};z=NR;print '
        src += ','.join(f'({value()} {choose(["&&", "||"])} {value()})' for _ in range(6)) + '}'
    elif mode == 22:
        src = f'{{x={field()};print '
        src += ','.join(f'sprintf("%*.*{choose("sdfega")}",{number_in(-8, 11)},{number_in(-3, 10)},{value()})'
                        for _ in range(4)) + '}'
    else:
        src = (f'BEGIN{{x={number()};y={text()}}} {{if({field()} {relation()} {value()}) next; '
               f'x+={field()}; if(NR>4) exit}} END{{print x,y,NR,FNR,$0}}')
    return src, ["-F", sep], data.encode()


def verify_remainders(seed, run, observed, reference):
    """Require a complete arithmetic explanation for a reference discrepancy.

    Replaying with every remainder expanded to use a rounded quotient must
    reproduce the entire reference output. Independently check the inputs
    and result of every executed remainder against the host fmod, and check
    that removing those observations leaves the original cawk output.
    """
    if seed % 24 != 0 or observed == reference:
        return False
    rounded = run(*generate(seed, "rounded"))
    if rounded != (0, reference):
        return False
    code, output = run(*generate(seed, "probe"))
    if code != 0:
        return False
    lines = []
    distinct = False
    for line in output.splitlines(keepends=True):
        if not line.startswith(b"__rem__ "):
            lines.append(line)
            continue
        try:
            x, y, z = map(float, line.split()[1:])
            if math.fmod(x, y) != z:
                return False
            if x - math.trunc(x / y) * float(y) != z:
                distinct = True
        except (ValueError, OverflowError, ZeroDivisionError):
            return False
    return distinct and b"".join(lines) == observed
