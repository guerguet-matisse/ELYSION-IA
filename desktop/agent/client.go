package agent

import (
	"bytes"
	"context"
	"crypto/sha256"
	"crypto/tls"
	"crypto/x509"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strings"
	"time"
)

// CertError : certificat du serveur non reconnu par le système (auto-signé). L'empreinte est montrée à
// l'utilisateur, qui la compare à celle donnée par son administrateur avant de l'approuver.
type CertError struct{ SHA256 string }

func (e *CertError) Error() string {
	return "certificat auto-signé : vérifiez son empreinte ci-dessous"
}

// normFP : accepte une empreinte collée avec espaces, « : » ou tirets, en minuscules ou majuscules.
func normFP(s string) string {
	return strings.ToUpper(strings.NewReplacer(":", "", " ", "", "-", "", "\t", "", "\n", "", "\r", "").Replace(s))
}

// trustLocal : approbation automatique pour un serveur installé sur ce PC (désactivable en test).
var trustLocal = true

// loopback : serveur installé sur ce PC même — la connexion ne quitte pas la machine.
func loopback(u *url.URL) bool {
	if !trustLocal {
		return false
	}
	h := u.Hostname()
	return h == "localhost" || h == "127.0.0.1" || h == "::1"
}

var ErrUnpaired = errors.New("PC non associé ou retiré")

func fingerprint(der []byte) string {
	h := sha256.Sum256(der)
	return strings.ToUpper(hex.EncodeToString(h[:]))
}

// httpClient : vérification normale par le système ; si une empreinte a été approuvée, SEUL ce certificat est accepté.
func httpClient(pin string, timeout time.Duration) *http.Client {
	cfg := &tls.Config{MinVersion: tls.VersionTLS12}
	if pin != "" {
		cfg.InsecureSkipVerify = true // remplacé par la vérification d'empreinte ci-dessous
		cfg.VerifyPeerCertificate = func(raw [][]byte, _ [][]*x509.Certificate) error {
			if len(raw) == 0 || !strings.EqualFold(fingerprint(raw[0]), pin) {
				return errors.New("le certificat du serveur a changé : association à refaire avec l'administrateur")
			}
			return nil
		}
	}
	return &http.Client{Timeout: timeout, Transport: &http.Transport{TLSClientConfig: cfg, Proxy: http.ProxyFromEnvironment}}
}

// probeCert : empreinte du certificat présenté (pour l'afficher), sans rien envoyer d'autre.
func probeCert(server string) (string, error) {
	u, err := url.Parse(server)
	if err != nil {
		return "", err
	}
	host := u.Host
	if u.Port() == "" {
		host += ":443"
	}
	conn, err := tls.Dial("tcp", host, &tls.Config{InsecureSkipVerify: true})
	if err != nil {
		return "", err
	}
	defer conn.Close()
	cs := conn.ConnectionState().PeerCertificates
	if len(cs) == 0 {
		return "", errors.New("aucun certificat")
	}
	return fingerprint(cs[0].Raw), nil
}

func classify(server string, err error) error {
	var ue *url.Error
	var uae x509.UnknownAuthorityError
	var hne x509.HostnameError
	var cie x509.CertificateInvalidError
	if errors.As(err, &ue) && (errors.As(err, &uae) || errors.As(err, &hne) || errors.As(err, &cie) || strings.Contains(err.Error(), "certificate")) {
		if fp, perr := probeCert(server); perr == nil {
			return &CertError{SHA256: fp}
		}
	}
	return err
}

type Client struct {
	cfg *Config
}

func (c *Client) do(ctx context.Context, method, path string, body any, out any, timeout time.Duration) (int, error) {
	c.cfg.mu.Lock()
	server, token, pin := c.cfg.Server, c.cfg.Token, c.cfg.PinSHA
	c.cfg.mu.Unlock()
	var rd io.Reader
	if body != nil {
		b, _ := json.Marshal(body)
		rd = bytes.NewReader(b)
	}
	req, err := http.NewRequestWithContext(ctx, method, server+"/api/v1"+path, rd)
	if err != nil {
		return 0, err
	}
	req.Header.Set("Content-Type", "application/json")
	if token != "" {
		req.Header.Set("Authorization", "Device "+token)
	}
	r, err := httpClient(pin, timeout).Do(req)
	if err != nil {
		return 0, classify(server, err)
	}
	defer r.Body.Close()
	data, _ := io.ReadAll(io.LimitReader(r.Body, 4<<20))
	if r.StatusCode == 401 {
		return 401, ErrUnpaired
	}
	if r.StatusCode >= 300 {
		var e struct{ Detail any }
		_ = json.Unmarshal(data, &e)
		return r.StatusCode, fmt.Errorf("serveur : %v", e.Detail)
	}
	if out != nil && len(data) > 0 {
		return r.StatusCode, json.Unmarshal(data, out)
	}
	return r.StatusCode, nil
}

// Pair : échange le code à usage unique contre un jeton propre à ce PC.
func (c *Client) Pair(server, code, name, goos, expect string) error {
	server = strings.TrimRight(strings.TrimSpace(server), "/")
	u, err := url.Parse(server)
	if err != nil || u.Host == "" || (u.Scheme != "https" && !(u.Scheme == "http" && (u.Hostname() == "localhost" || u.Hostname() == "127.0.0.1"))) {
		return errors.New("adresse du serveur invalide (https://… attendu)")
	}
	c.cfg.mu.Lock()
	if c.cfg.Server != server {
		c.cfg.PinSHA = "" // nouvelle adresse : l'empreinte approuvée ne vaut plus
	}
	c.cfg.Server, c.cfg.Token = server, ""
	c.cfg.mu.Unlock()
	err = c.pair(code, name, goos)
	var ce *CertError
	if errors.As(err, &ce) {
		// Certificat auto-signé approuvé sans recopie manuelle dans deux cas seulement :
		// - serveur sur ce PC même (localhost) : rien ne transite par le réseau ;
		// - empreinte fournie par la page ELYSION (Paramètres → Mes PC) identique à celle présentée.
		if loopback(u) || (expect != "" && normFP(expect) == ce.SHA256) {
			c.cfg.mu.Lock()
			c.cfg.PinSHA = ce.SHA256
			c.cfg.mu.Unlock()
			err = c.pair(code, name, goos)
		}
	}
	return err
}

func (c *Client) pair(code, name, goos string) error {
	var res struct {
		DeviceID string `json:"device_id"`
		Token    string `json:"token"`
		User     string `json:"user"`
		Tenant   string `json:"tenant"`
	}
	if _, err := c.do(context.Background(), "POST", "/agent/pair", map[string]string{"code": code, "name": name, "os": goos}, &res, 15*time.Second); err != nil {
		return err
	}
	c.cfg.mu.Lock()
	c.cfg.Token, c.cfg.DeviceID, c.cfg.User, c.cfg.Tenant = res.Token, res.DeviceID, res.User, res.Tenant
	c.cfg.mu.Unlock()
	return c.cfg.Save()
}

type request struct {
	ID string `json:"id"`
	Q  string `json:"q"`
	K  int    `json:"k"`
}

// Poll : attend les demandes de recherche de son propriétaire et y répond avec l'index local.
func (c *Client) Poll(ctx context.Context, ix *Index, wait int) error {
	var res struct {
		Requests []request `json:"requests"`
	}
	if _, err := c.do(ctx, "GET", fmt.Sprintf("/agent/poll?wait=%d", wait), nil, &res, time.Duration(wait+15)*time.Second); err != nil {
		return err
	}
	for _, r := range res.Requests {
		k := r.K
		if k <= 0 || k > 10 {
			k = 8
		}
		hits := ix.Search(cut(r.Q, 2000), k)
		if hits == nil {
			hits = []Hit{}
		}
		_, _ = c.do(ctx, "POST", "/agent/results/"+url.PathEscape(r.ID), map[string]any{"results": hits}, nil, 10*time.Second)
	}
	return nil
}

func (c *Client) SendStats(s Stats, folders int) {
	_, _ = c.do(context.Background(), "POST", "/agent/stats", map[string]any{"files": s.Files, "chunks": s.Chunks,
		"unreadable": s.Unreadable, "folders": folders, "version": Version}, nil, 10*time.Second)
}
