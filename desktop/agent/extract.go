package agent

import (
	"archive/zip"
	"bytes"
	"encoding/xml"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"unicode/utf8"
)

const (
	MaxFileBytes = 25 << 20  // fichiers plus gros : ignorés
	maxXMLBytes  = 60 << 20  // garde contre les archives piégées (zip bomb)
	maxTextBytes = 2 << 20   // texte conservé par fichier
)

var Extensions = map[string]bool{".txt": true, ".md": true, ".csv": true, ".log": false, ".docx": true, ".xlsx": true,
	".pptx": true, ".odt": true, ".ods": true, ".odp": true, ".pdf": true, ".rtf": false}

var ErrUnreadable = errors.New("contenu illisible")

// Extract lit le texte d'un fichier, sans jamais l'exécuter ni l'ouvrir avec une autre application.
func Extract(path string) (string, error) {
	ext := strings.ToLower(filepath.Ext(path))
	var s string
	var err error
	switch ext {
	case ".txt", ".md", ".csv":
		var b []byte
		if b, err = readLimited(path); err == nil {
			s = decodeText(b)
		}
	case ".docx":
		s, err = ooxml(path, func(n string) bool { return n == "word/document.xml" || strings.HasPrefix(n, "word/header") || strings.HasPrefix(n, "word/footer") })
	case ".pptx":
		s, err = ooxml(path, func(n string) bool { return strings.HasPrefix(n, "ppt/slides/slide") && strings.HasSuffix(n, ".xml") })
	case ".xlsx":
		s, err = xlsx(path)
	case ".odt", ".ods", ".odp":
		s, err = ooxml(path, func(n string) bool { return n == "content.xml" })
	case ".pdf":
		var b []byte
		if b, err = readLimited(path); err == nil {
			s, err = PDFText(b)
		}
	default:
		return "", fmt.Errorf("format non pris en charge : %s", ext)
	}
	if err != nil {
		return "", err
	}
	s = strings.TrimSpace(s)
	if len(s) > maxTextBytes {
		s = s[:maxTextBytes]
	}
	if s == "" {
		return "", ErrUnreadable
	}
	return s, nil
}

func readLimited(path string) ([]byte, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	return io.ReadAll(io.LimitReader(f, MaxFileBytes+1))
}

// decodeText : UTF-8 (avec ou sans BOM), sinon Windows-1252 / Latin-1.
func decodeText(b []byte) string {
	b = bytes.TrimPrefix(b, []byte{0xEF, 0xBB, 0xBF})
	if utf8.Valid(b) {
		return string(b)
	}
	return latin1(b)
}

var cp1252 = map[byte]rune{0x80: '€', 0x82: '‚', 0x85: '…', 0x8C: 'Œ', 0x91: '‘', 0x92: '’', 0x93: '“', 0x94: '”', 0x96: '–', 0x97: '—', 0x9C: 'œ'}

func latin1(b []byte) string {
	var sb strings.Builder
	for _, c := range b {
		if r, ok := cp1252[c]; ok {
			sb.WriteRune(r)
		} else {
			sb.WriteRune(rune(c))
		}
	}
	return sb.String()
}

func entryNum(n string) int {
	base := strings.TrimSuffix(filepath.Base(n), ".xml")
	i := len(base)
	for i > 0 && base[i-1] >= '0' && base[i-1] <= '9' {
		i--
	}
	v, _ := strconv.Atoi(base[i:])
	return v
}

// ooxml : texte des balises <t>/<text:p> des parties XML choisies (Word, PowerPoint, OpenDocument).
func ooxml(path string, want func(string) bool) (string, error) {
	z, err := zip.OpenReader(path)
	if err != nil {
		return "", err
	}
	defer z.Close()
	var files []*zip.File
	for _, f := range z.File {
		if want(f.Name) {
			files = append(files, f)
		}
	}
	sort.Slice(files, func(i, j int) bool {
		if strings.HasPrefix(files[i].Name, "word/document") != strings.HasPrefix(files[j].Name, "word/document") {
			return strings.HasPrefix(files[i].Name, "word/document")
		}
		return entryNum(files[i].Name) < entryNum(files[j].Name)
	})
	var sb strings.Builder
	for _, f := range files {
		rc, err := f.Open()
		if err != nil {
			return "", err
		}
		err = xmlText(io.LimitReader(rc, maxXMLBytes), &sb)
		rc.Close()
		if err != nil {
			return "", err
		}
		sb.WriteString("\n")
	}
	return sb.String(), nil
}

func xmlText(r io.Reader, sb *strings.Builder) error {
	d := xml.NewDecoder(r)
	d.Strict = false
	in := 0
	for {
		tok, err := d.Token()
		if err == io.EOF {
			return nil
		}
		if err != nil {
			return err
		}
		switch t := tok.(type) {
		case xml.StartElement:
			switch t.Name.Local {
			case "t", "p", "h", "span", "a":
				if t.Name.Local == "t" || t.Name.Space == "urn:oasis:names:tc:opendocument:xmlns:text:1.0" {
					in++
				}
			case "tab":
				sb.WriteString("\t")
			case "br", "line-break":
				sb.WriteString("\n")
			case "s":
				if t.Name.Space == "urn:oasis:names:tc:opendocument:xmlns:text:1.0" {
					sb.WriteString(" ")
				}
			}
		case xml.EndElement:
			switch t.Name.Local {
			case "t", "span", "a":
				if t.Name.Local == "t" || t.Name.Space == "urn:oasis:names:tc:opendocument:xmlns:text:1.0" {
					in--
				}
			case "p", "h":
				if t.Name.Space == "urn:oasis:names:tc:opendocument:xmlns:text:1.0" {
					in--
				}
				sb.WriteString("\n")
			case "tc", "table-cell":
				sb.WriteString(" | ")
			}
		case xml.CharData:
			if in > 0 {
				sb.Write(t)
			}
		}
		if sb.Len() > maxTextBytes {
			return nil
		}
	}
}

// xlsx : une ligne de texte par ligne de feuille, cellules séparées par « | ».
func xlsx(path string) (string, error) {
	z, err := zip.OpenReader(path)
	if err != nil {
		return "", err
	}
	defer z.Close()
	var shared []string
	var sheets []*zip.File
	for _, f := range z.File {
		if f.Name == "xl/sharedStrings.xml" {
			rc, err := f.Open()
			if err != nil {
				return "", err
			}
			shared, err = sharedStrings(io.LimitReader(rc, maxXMLBytes))
			rc.Close()
			if err != nil {
				return "", err
			}
		} else if strings.HasPrefix(f.Name, "xl/worksheets/sheet") && strings.HasSuffix(f.Name, ".xml") {
			sheets = append(sheets, f)
		}
	}
	sort.Slice(sheets, func(i, j int) bool { return entryNum(sheets[i].Name) < entryNum(sheets[j].Name) })
	var sb strings.Builder
	for _, f := range sheets {
		rc, err := f.Open()
		if err != nil {
			return "", err
		}
		err = sheetText(io.LimitReader(rc, maxXMLBytes), shared, &sb)
		rc.Close()
		if err != nil {
			return "", err
		}
	}
	return sb.String(), nil
}

func sharedStrings(r io.Reader) ([]string, error) {
	d := xml.NewDecoder(r)
	var out []string
	var cur strings.Builder
	inT := false
	for {
		tok, err := d.Token()
		if err == io.EOF {
			return out, nil
		}
		if err != nil {
			return nil, err
		}
		switch t := tok.(type) {
		case xml.StartElement:
			if t.Name.Local == "si" {
				cur.Reset()
			}
			inT = inT || t.Name.Local == "t"
		case xml.EndElement:
			if t.Name.Local == "t" {
				inT = false
			} else if t.Name.Local == "si" {
				out = append(out, cur.String())
			}
		case xml.CharData:
			if inT {
				cur.Write(t)
			}
		}
	}
}

func sheetText(r io.Reader, shared []string, sb *strings.Builder) error {
	d := xml.NewDecoder(r)
	var cells []string
	typ, inV := "", false
	var val strings.Builder
	for {
		tok, err := d.Token()
		if err == io.EOF {
			return nil
		}
		if err != nil {
			return err
		}
		switch t := tok.(type) {
		case xml.StartElement:
			switch t.Name.Local {
			case "row":
				cells = cells[:0]
			case "c":
				typ = ""
				for _, a := range t.Attr {
					if a.Name.Local == "t" {
						typ = a.Value
					}
				}
				val.Reset()
			case "v", "t":
				inV = true
			}
		case xml.EndElement:
			switch t.Name.Local {
			case "v", "t":
				inV = false
			case "c":
				v := val.String()
				if typ == "s" {
					if i, err := strconv.Atoi(v); err == nil && i >= 0 && i < len(shared) {
						v = shared[i]
					}
				}
				if strings.TrimSpace(v) != "" {
					cells = append(cells, strings.TrimSpace(v))
				}
			case "row":
				if len(cells) > 0 {
					sb.WriteString(strings.Join(cells, " | ") + "\n")
				}
			}
		case xml.CharData:
			if inV {
				val.Write(t)
			}
		}
		if sb.Len() > maxTextBytes {
			return nil
		}
	}
}
