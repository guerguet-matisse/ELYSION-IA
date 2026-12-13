package agent

// Lecture du texte des PDF, sans bibliothèque externe : objets (y compris flux d'objets compressés), pages,
// polices et tables ToUnicode, opérateurs de texte. Les PDF scannés (images) ou chiffrés ne sont pas lus.

import (
	"bytes"
	"compress/zlib"
	"encoding/ascii85"
	"errors"
	"io"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"unicode/utf16"
)

type pdfName string
type pdfRef struct{ N, G int }
type pdfOp string
type pdfDict map[string]any

type pdfObj struct {
	val    any
	stream []byte // brut (avant décompression)
}

type lexer struct {
	b []byte
	i int
}

func isWS(c byte) bool    { return c == ' ' || c == '\n' || c == '\r' || c == '\t' || c == '\f' || c == 0 }
func isDelim(c byte) bool { return strings.IndexByte("()<>[]{}/%", c) >= 0 }

func (l *lexer) ws() {
	for l.i < len(l.b) {
		c := l.b[l.i]
		if isWS(c) {
			l.i++
		} else if c == '%' {
			for l.i < len(l.b) && l.b[l.i] != '\n' && l.b[l.i] != '\r' {
				l.i++
			}
		} else {
			return
		}
	}
}

func (l *lexer) word() string {
	s := l.i
	for l.i < len(l.b) && !isWS(l.b[l.i]) && !isDelim(l.b[l.i]) {
		l.i++
	}
	return string(l.b[s:l.i])
}

// value lit un objet ; les mots-clés non reconnus sont renvoyés comme opérateurs (flux de contenu).
func (l *lexer) value(depth int) (any, bool) {
	l.ws()
	if l.i >= len(l.b) || depth > 64 {
		return nil, false
	}
	c := l.b[l.i]
	switch {
	case c == '/':
		l.i++
		return pdfName(l.word()), true
	case c == '(':
		return l.literal(), true
	case c == '<' && l.i+1 < len(l.b) && l.b[l.i+1] == '<':
		l.i += 2
		d := pdfDict{}
		for {
			l.ws()
			if l.i+1 < len(l.b) && l.b[l.i] == '>' && l.b[l.i+1] == '>' {
				l.i += 2
				return d, true
			}
			k, ok := l.value(depth + 1)
			if !ok {
				return d, true
			}
			kn, isName := k.(pdfName)
			v, ok := l.value(depth + 1)
			if !ok {
				return d, true
			}
			if isName {
				d[string(kn)] = v
			}
		}
	case c == '<':
		l.i++
		s := l.i
		for l.i < len(l.b) && l.b[l.i] != '>' {
			l.i++
		}
		h := strings.Map(func(r rune) rune {
			if strings.ContainsRune("0123456789abcdefABCDEF", r) {
				return r
			}
			return -1
		}, string(l.b[s:l.i]))
		l.i++
		if len(h)%2 == 1 {
			h += "0"
		}
		out := make([]byte, len(h)/2)
		for j := range out {
			v, _ := strconv.ParseUint(h[2*j:2*j+2], 16, 8)
			out[j] = byte(v)
		}
		return out, true
	case c == '[':
		l.i++
		var a []any
		for {
			l.ws()
			if l.i < len(l.b) && l.b[l.i] == ']' {
				l.i++
				return a, true
			}
			v, ok := l.value(depth + 1)
			if !ok {
				return a, true
			}
			a = append(a, v)
		}
	case c == ']' || c == '>' || c == ')' || c == '{' || c == '}':
		l.i++
		return pdfOp(string(c)), true
	}
	w := l.word()
	if w == "" {
		l.i++
		return pdfOp(""), true
	}
	if n, err := strconv.ParseFloat(w, 64); err == nil {
		if !strings.ContainsAny(w, ".") { // entier : peut-être une référence « N G R »
			save := l.i
			l.ws()
			g := l.word()
			l.ws()
			if gi, err := strconv.Atoi(g); err == nil && l.i < len(l.b) && l.b[l.i] == 'R' && (l.i+1 >= len(l.b) || isWS(l.b[l.i+1]) || isDelim(l.b[l.i+1])) {
				l.i++
				return pdfRef{int(n), gi}, true
			}
			l.i = save
		}
		return n, true
	}
	return pdfOp(w), true
}

func (l *lexer) literal() []byte {
	l.i++
	var out []byte
	depth := 1
	for l.i < len(l.b) {
		c := l.b[l.i]
		l.i++
		switch c {
		case '(':
			depth++
			out = append(out, c)
		case ')':
			depth--
			if depth == 0 {
				return out
			}
			out = append(out, c)
		case '\\':
			if l.i >= len(l.b) {
				return out
			}
			e := l.b[l.i]
			l.i++
			switch e {
			case 'n':
				out = append(out, '\n')
			case 'r':
				out = append(out, '\r')
			case 't':
				out = append(out, '\t')
			case 'b', 'f':
			case '\r':
				if l.i < len(l.b) && l.b[l.i] == '\n' {
					l.i++
				}
			case '\n':
			default:
				if e >= '0' && e <= '7' {
					v := int(e - '0')
					for k := 0; k < 2 && l.i < len(l.b) && l.b[l.i] >= '0' && l.b[l.i] <= '7'; k++ {
						v = v*8 + int(l.b[l.i]-'0')
						l.i++
					}
					out = append(out, byte(v))
				} else {
					out = append(out, e)
				}
			}
		default:
			out = append(out, c)
		}
	}
	return out
}

var objRe = regexp.MustCompile(`(\d+)\s+(\d+)\s+obj\b`)

type pdfDoc struct {
	objs  map[int]*pdfObj
	cache map[int][]byte
}

func (d *pdfDoc) get(v any) any {
	for i := 0; i < 8; i++ {
		r, ok := v.(pdfRef)
		if !ok {
			return v
		}
		o := d.objs[r.N]
		if o == nil {
			return nil
		}
		v = o.val
	}
	return v
}

func (d *pdfDoc) dict(v any) pdfDict {
	x, _ := d.get(v).(pdfDict)
	return x
}

// data : contenu décompressé du flux de l'objet référencé.
func (d *pdfDoc) data(v any) []byte {
	r, ok := v.(pdfRef)
	if !ok {
		return nil
	}
	if b, ok := d.cache[r.N]; ok {
		return b
	}
	o := d.objs[r.N]
	if o == nil || o.stream == nil {
		return nil
	}
	dict, _ := o.val.(pdfDict)
	b := decodeStream(dict, o.stream)
	d.cache[r.N] = b
	return b
}

func decodeStream(dict pdfDict, raw []byte) []byte {
	var filters []string
	switch f := dict["Filter"].(type) {
	case pdfName:
		filters = []string{string(f)}
	case []any:
		for _, x := range f {
			if n, ok := x.(pdfName); ok {
				filters = append(filters, string(n))
			}
		}
	}
	b := raw
	for _, f := range filters {
		switch f {
		case "ASCII85Decode", "A85":
			t := bytes.TrimSpace(b)
			t = bytes.TrimPrefix(t, []byte("<~"))
			if i := bytes.Index(t, []byte("~>")); i >= 0 {
				t = t[:i]
			}
			out := make([]byte, len(t)*4/5+8)
			n, _, err := ascii85.Decode(out, t, true)
			if err != nil {
				return nil
			}
			b = out[:n]
			continue
		case "ASCIIHexDecode", "AHx":
			l := &lexer{b: append(append([]byte{'<'}, bytes.TrimSuffix(bytes.TrimSpace(b), []byte(">"))...), '>')}
			v, _ := l.value(0)
			b, _ = v.([]byte)
			continue
		case "FlateDecode", "Fl":
		default:
			return nil // images, chiffrement… : ignorés
		}
		zr, err := zlib.NewReader(bytes.NewReader(b))
		if err != nil {
			return nil
		}
		out, err := io.ReadAll(io.LimitReader(zr, 64<<20))
		if len(out) == 0 && err != nil {
			return nil
		}
		b = out
	}
	return b
}

func parsePDF(b []byte) (*pdfDoc, error) {
	if !bytes.HasPrefix(bytes.TrimLeft(b, " \r\n\t"), []byte("%PDF")) {
		return nil, errors.New("pas un PDF")
	}
	if bytes.Contains(b, []byte("/Encrypt")) {
		return nil, errors.New("PDF protégé")
	}
	d := &pdfDoc{objs: map[int]*pdfObj{}, cache: map[int][]byte{}}
	for _, m := range objRe.FindAllSubmatchIndex(b, -1) {
		n, _ := strconv.Atoi(string(b[m[2]:m[3]]))
		l := &lexer{b: b, i: m[1]}
		v, ok := l.value(0)
		if !ok {
			continue
		}
		o := &pdfObj{val: v}
		l.ws()
		if bytes.HasPrefix(b[l.i:], []byte("stream")) {
			s := l.i + 6
			if s < len(b) && b[s] == '\r' {
				s++
			}
			if s < len(b) && b[s] == '\n' {
				s++
			}
			end := -1
			if dict, ok := v.(pdfDict); ok {
				if ln, ok := dict["Length"].(float64); ok && s+int(ln) <= len(b) && bytes.Contains(b[s+int(ln):min(len(b), s+int(ln)+20)], []byte("endstream")) {
					end = s + int(ln)
				}
			}
			if end < 0 {
				if k := bytes.Index(b[s:], []byte("endstream")); k >= 0 {
					end = s + k
				} else {
					end = len(b)
				}
			}
			o.stream = b[s:end]
		}
		d.objs[n] = o // la dernière définition l'emporte (mises à jour incrémentales)
	}
	// flux d'objets (PDF 1.5+) : polices et pages peuvent y être rangées
	for n, o := range d.objs {
		dict, ok := o.val.(pdfDict)
		if !ok || dict["Type"] != pdfName("ObjStm") || o.stream == nil {
			continue
		}
		data := d.data(pdfRef{n, 0})
		cnt, _ := dict["N"].(float64)
		first, _ := dict["First"].(float64)
		if data == nil || int(first) > len(data) {
			continue
		}
		hl := &lexer{b: data[:int(first)]}
		for k := 0; k < int(cnt); k++ {
			a, ok1 := hl.value(0)
			off, ok2 := hl.value(0)
			an, okA := a.(float64)
			of, okO := off.(float64)
			if !ok1 || !ok2 || !okA || !okO || int(first)+int(of) >= len(data) {
				break
			}
			if _, exists := d.objs[int(an)]; exists {
				continue
			}
			vl := &lexer{b: data, i: int(first) + int(of)}
			if v, ok := vl.value(0); ok {
				d.objs[int(an)] = &pdfObj{val: v}
			}
		}
	}
	return d, nil
}

type pdfFont struct {
	cmap    map[int]string
	codeLen int
	cid     bool
}

func parseCMap(b []byte) (map[int]string, int) {
	m, codeLen := map[int]string{}, 1
	l := &lexer{b: b}
	var stack []any
	mode := ""
	for {
		v, ok := l.value(0)
		if !ok {
			break
		}
		if op, isOp := v.(pdfOp); isOp {
			switch string(op) {
			case "beginbfchar", "beginbfrange", "begincodespacerange":
				mode, stack = string(op), nil
			case "endbfchar":
				for i := 0; i+1 < len(stack); i += 2 {
					src, ok1 := stack[i].([]byte)
					dst, ok2 := stack[i+1].([]byte)
					if ok1 && ok2 {
						m[code(src)] = utf16be(dst)
						codeLen = max(codeLen, len(src))
					}
				}
				mode, stack = "", nil
			case "endbfrange":
				for i := 0; i+2 < len(stack); i += 3 {
					lo, ok1 := stack[i].([]byte)
					hi, ok2 := stack[i+1].([]byte)
					if !ok1 || !ok2 {
						continue
					}
					codeLen = max(codeLen, len(lo))
					a, z := code(lo), code(hi)
					if z-a > 65535 || z < a {
						continue
					}
					switch dst := stack[i+2].(type) {
					case []byte:
						base := []rune(utf16be(dst))
						for c := a; c <= z && len(base) > 0; c++ {
							r := append([]rune{}, base...)
							r[len(r)-1] += rune(c - a)
							m[c] = string(r)
						}
					case []any:
						for k, x := range dst {
							if bs, ok := x.([]byte); ok && a+k <= z {
								m[a+k] = utf16be(bs)
							}
						}
					}
				}
				mode, stack = "", nil
			case "endcodespacerange":
				if len(stack) > 0 {
					if bs, ok := stack[0].([]byte); ok {
						codeLen = max(codeLen, len(bs))
					}
				}
				mode, stack = "", nil
			}
			continue
		}
		if mode != "" {
			stack = append(stack, v)
		}
	}
	return m, codeLen
}

func code(b []byte) int {
	v := 0
	for _, c := range b {
		v = v<<8 | int(c)
	}
	return v
}

func utf16be(b []byte) string {
	if len(b)%2 == 1 {
		return string(b)
	}
	u := make([]uint16, len(b)/2)
	for i := range u {
		u[i] = uint16(b[2*i])<<8 | uint16(b[2*i+1])
	}
	return string(utf16.Decode(u))
}

func (d *pdfDoc) font(v any) *pdfFont {
	fd := d.dict(v)
	if fd == nil {
		return nil
	}
	f := &pdfFont{codeLen: 1}
	if fd["Subtype"] == pdfName("Type0") {
		f.cid, f.codeLen = true, 2
	}
	if tu, ok := fd["ToUnicode"]; ok {
		if b := d.data(tu); b != nil {
			f.cmap, f.codeLen = parseCMap(b)
			if f.cid && f.codeLen < 2 {
				f.codeLen = 2
			}
		}
	}
	return f
}

func (f *pdfFont) decode(s []byte) string {
	if f == nil || f.cmap == nil {
		if f != nil && f.cid {
			return "" // police composite sans table Unicode : illisible
		}
		return latin1(s)
	}
	var sb strings.Builder
	for i := 0; i+f.codeLen <= len(s); i += f.codeLen {
		if t, ok := f.cmap[code(s[i:i+f.codeLen])]; ok {
			sb.WriteString(t)
		} else if f.codeLen == 1 {
			sb.WriteString(latin1(s[i : i+1]))
		}
	}
	return sb.String()
}

func (d *pdfDoc) pageText(page pdfDict, sb *strings.Builder) {
	res := d.dict(page["Resources"])
	for p := page; res == nil && p != nil; { // ressources héritées du nœud parent
		p = d.dict(p["Parent"])
		if p != nil {
			res = d.dict(p["Resources"])
		}
	}
	fonts := map[string]*pdfFont{}
	if res != nil {
		for name, ref := range d.dict(res["Font"]) {
			fonts[name] = d.font(ref)
		}
	}
	var content []byte
	switch c := page["Contents"].(type) {
	case pdfRef:
		if arr, ok := d.get(c).([]any); ok {
			for _, x := range arr {
				content = append(append(content, d.data(x)...), '\n')
			}
		} else {
			content = d.data(c)
		}
	case []any:
		for _, x := range c {
			content = append(append(content, d.data(x)...), '\n')
		}
	}
	runText(content, fonts, sb)
	sb.WriteString("\n")
}

func runText(content []byte, fonts map[string]*pdfFont, sb *strings.Builder) {
	l := &lexer{b: content}
	var ops []any
	var cur *pdfFont
	lastY, haveY := 0.0, false
	nl := func() {
		if sb.Len() > 0 && !strings.HasSuffix(sb.String(), "\n") {
			sb.WriteString("\n")
		}
	}
	num := func(i int) float64 {
		if i < len(ops) {
			if f, ok := ops[i].(float64); ok {
				return f
			}
		}
		return 0
	}
	for steps := 0; steps < 5_000_000; steps++ {
		v, ok := l.value(0)
		if !ok {
			return
		}
		op, isOp := v.(pdfOp)
		if !isOp {
			ops = append(ops, v)
			continue
		}
		switch string(op) {
		case "BI": // image en ligne : sautée
			if k := bytes.Index(content[l.i:], []byte("EI")); k >= 0 {
				l.i += k + 2
			}
		case "Tf":
			if len(ops) >= 1 {
				if n, ok := ops[0].(pdfName); ok {
					cur = fonts[string(n)]
				}
			}
		case "Tj", "'", "\"":
			if op != "Tj" {
				nl()
			}
			if len(ops) > 0 {
				if s, ok := ops[len(ops)-1].([]byte); ok {
					sb.WriteString(cur.decode(s))
				}
			}
		case "TJ":
			if len(ops) > 0 {
				if arr, ok := ops[len(ops)-1].([]any); ok {
					for _, x := range arr {
						switch t := x.(type) {
						case []byte:
							sb.WriteString(cur.decode(t))
						case float64:
							if t < -180 && !strings.HasSuffix(sb.String(), " ") {
								sb.WriteString(" ")
							}
						}
					}
				}
			}
		case "Td", "TD":
			if num(1) != 0 {
				nl()
			} else if num(0) > 0 && !strings.HasSuffix(sb.String(), " ") {
				sb.WriteString(" ")
			}
		case "Tm":
			y := num(5)
			if haveY && y != lastY {
				nl()
			} else if haveY && !strings.HasSuffix(sb.String(), " ") {
				sb.WriteString(" ")
			}
			lastY, haveY = y, true
		case "T*", "ET":
			nl()
		}
		ops = ops[:0]
		if sb.Len() > maxTextBytes {
			return
		}
	}
}

// pageOrder : pages dans l'ordre de l'arbre /Pages du catalogue ; à défaut, dans l'ordre des objets.
func (d *pdfDoc) pageOrder() []int {
	var out []int
	seen := map[int]bool{}
	var walk func(v any, depth int)
	walk = func(v any, depth int) {
		r, ok := v.(pdfRef)
		if !ok || seen[r.N] || depth > 50 {
			return
		}
		seen[r.N] = true
		n := d.dict(r)
		switch n["Type"] {
		case pdfName("Page"):
			out = append(out, r.N)
		case pdfName("Pages"):
			kids, _ := d.get(n["Kids"]).([]any)
			for _, k := range kids {
				walk(k, depth+1)
			}
		}
	}
	for _, o := range d.objs {
		if dict, ok := o.val.(pdfDict); ok && dict["Type"] == pdfName("Catalog") {
			walk(dict["Pages"], 0)
			break
		}
	}
	if len(out) == 0 {
		for n, o := range d.objs {
			if dict, ok := o.val.(pdfDict); ok && dict["Type"] == pdfName("Page") {
				out = append(out, n)
			}
		}
		sort.Ints(out)
	}
	return out
}

// PDFText : texte de toutes les pages, dans l'ordre du document.
func PDFText(b []byte) (string, error) {
	d, err := parsePDF(b)
	if err != nil {
		return "", err
	}
	nums := d.pageOrder()
	var sb strings.Builder
	for _, n := range nums {
		d.pageText(d.objs[n].val.(pdfDict), &sb)
		if sb.Len() > maxTextBytes {
			break
		}
	}
	s := strings.TrimSpace(sb.String())
	if !Lisible(s) {
		return "", ErrUnreadable // PDF scanné ou encodage non pris en charge : signalé, jamais inventé
	}
	return s, nil
}
