// Package agent : agent ELYSION installé sur le PC de chaque utilisateur.
// Il indexe SES dossiers personnels (jamais les dossiers système), garde l'index sur le PC, et ne transmet que les
// passages utiles à une question posée par SON propriétaire, via le serveur ELYSION de l'entreprise.
package agent

import (
	"strings"
	"unicode"
	"unicode/utf8"
)

const Version = "1.6.1"

var fold = strings.NewReplacer(
	"à", "a", "â", "a", "ä", "a", "á", "a", "ã", "a", "å", "a", "ç", "c", "é", "e", "è", "e", "ê", "e", "ë", "e",
	"î", "i", "ï", "i", "í", "i", "ì", "i", "ô", "o", "ö", "o", "ó", "o", "ò", "o", "õ", "o", "ù", "u", "û", "u",
	"ü", "u", "ú", "u", "ÿ", "y", "ñ", "n", "œ", "oe", "æ", "ae", "’", "'")

var stop = map[string]bool{}

func init() {
	for _, w := range strings.Fields("le la les un une des de du d l et ou a au aux en dans sur pour par avec sans ce cet cette ces " +
		"qui que quoi quel quelle quels quelles est sont ete etre avoir ai as avons avez ont il elle ils elles on nous vous je tu " +
		"me te se mon ma mes ton ta tes son sa ses notre nos votre vos leur leurs y ne pas plus moins tres the of and to in is") {
		stop[w] = true
	}
}

// Tokens : minuscules, sans accents, sans mots vides, 2 caractères minimum.
func Tokens(s string) []string {
	s = fold.Replace(strings.ToLower(s))
	var out []string
	for _, w := range strings.FieldsFunc(s, func(r rune) bool { return !unicode.IsLetter(r) && !unicode.IsDigit(r) }) {
		if utf8.RuneCountInString(w) >= 2 && !stop[w] {
			out = append(out, w)
		}
	}
	return out
}

// Chunks : passages d'environ 900 caractères, coupés aux paragraphes puis aux phrases, avec un léger recouvrement.
func Chunks(text string) []string {
	text = strings.ReplaceAll(text, "\r\n", "\n")
	var out []string
	var cur strings.Builder
	flush := func() {
		if s := strings.TrimSpace(cur.String()); s != "" {
			out = append(out, s)
		}
		cur.Reset()
	}
	for _, para := range strings.Split(text, "\n") {
		para = strings.TrimSpace(para)
		if para == "" {
			continue
		}
		for len(para) > 1200 { // paragraphe très long : découpe à un espace
			cut := strings.LastIndex(para[:900], " ")
			if cut < 300 {
				cut = 900
			}
			if cur.Len() > 0 {
				flush()
			}
			out = append(out, strings.TrimSpace(para[:cut]))
			para = strings.TrimSpace(para[cut:])
		}
		if cur.Len()+len(para) > 900 && cur.Len() > 0 {
			prev := cur.String()
			flush()
			if tail := lastSentence(prev); tail != "" { // recouvrement : dernière phrase reprise
				cur.WriteString(tail + "\n")
			}
		}
		cur.WriteString(para + "\n")
	}
	flush()
	return out
}

func lastSentence(s string) string {
	s = strings.TrimSpace(s)
	i := strings.LastIndexAny(s[:max(0, len(s)-1)], ".!?\n")
	if i < 0 || len(s)-i > 200 {
		return ""
	}
	return strings.TrimSpace(s[i+1:])
}

// Lisible : texte majoritairement fait de lettres (rejette les PDF mal décodés).
func Lisible(s string) bool {
	letters, total := 0, 0
	for _, r := range s {
		if unicode.IsSpace(r) {
			continue
		}
		total++
		if unicode.IsLetter(r) || unicode.IsDigit(r) || strings.ContainsRune(".,;:'\"()-€%/", r) {
			letters++
		}
	}
	return total >= 20 && letters*100/total >= 75
}

// cut : tronque sans couper un caractère.
func cut(s string, n int) string {
	if len(s) <= n {
		return s
	}
	for n > 0 && !utf8.RuneStart(s[n]) {
		n--
	}
	return s[:n]
}
