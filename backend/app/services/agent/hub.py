"""Relais entre l'assistant et les agents installés sur les PC.

Chaque agent garde une requête « en attente » (long-poll, asynchrone : aucun fil bloqué par PC connecté). Quand son
propriétaire pose une question, le serveur dépose une demande de recherche dans la file de CET appareil et attend
les passages quelques secondes. Rien n'est conservé : demandes et résultats ne vivent qu'en mémoire.
Un seul processus serveur (uvicorn sans workers multiples) : c'est la configuration livrée."""
import asyncio
import concurrent.futures as cf
import secrets
import threading
import time

ONLINE_S = 40  # appareil considéré en ligne s'il a interrogé le serveur depuis moins de 40 s


class AgentHub:
    """Une seule attente active par appareil : la plus récente. Une connexion abandonnée (agent redémarré, réseau
    coupé) est libérée dès qu'une nouvelle arrive, et ne peut donc jamais capter une demande à sa place."""

    def __init__(self):
        self.loop: asyncio.AbstractEventLoop | None = None
        self.waiters: dict[str, asyncio.Future] = {}
        self.backlog: dict[str, list[dict]] = {}
        self.pending: dict[str, tuple[str, cf.Future]] = {}
        self.active: dict[str, int] = {}
        self.seen: dict[str, float] = {}
        self.lock = threading.Lock()

    def _take(self, did: str) -> list[dict]:
        return [i for i in self.backlog.pop(did, []) if i["id"] in self.pending]  # demandes expirées : jamais transmises

    async def poll(self, did: str, timeout: float = 25) -> list[dict]:
        self.loop = asyncio.get_running_loop()
        fut = self.loop.create_future()
        with self.lock:
            old = self.waiters.get(did)
            self.waiters[did] = fut
            self.active[did] = self.active.get(did, 0) + 1
            self.seen[did] = time.monotonic()
            items = self._take(did)
        if old is not None and not old.done():
            old.set_result(None)  # ancienne attente libérée (vide)
        try:
            if not items:
                try:
                    await asyncio.wait_for(fut, timeout)
                except (asyncio.TimeoutError, TimeoutError):
                    pass
                with self.lock:
                    items = self._take(did) if self.waiters.get(did) is fut else []
            return items
        finally:
            with self.lock:
                if self.waiters.get(did) is fut:
                    del self.waiters[did]
                self.active[did] = max(0, self.active.get(did, 1) - 1)
                self.seen[did] = time.monotonic()

    def online(self, did: str) -> bool:
        with self.lock:
            return self.active.get(did, 0) > 0 or time.monotonic() - self.seen.get(did, -1e9) < ONLINE_S

    def _wake(self, did: str) -> None:  # dans la boucle d'événements
        w = self.waiters.get(did)
        if w is not None and not w.done():
            w.set_result(None)

    def ask(self, dids: list[str], query: str, k: int, timeout: float) -> dict[str, list]:
        """Appelé depuis un fil de travail (requête de chat). → {appareil: résultats} pour ceux qui ont répondu à temps."""
        if not dids or self.loop is None:
            return {}
        futs: dict[str, tuple[str, cf.Future]] = {}
        with self.lock:
            for did in dids:
                rid = secrets.token_urlsafe(16)
                f: cf.Future = cf.Future()
                self.pending[rid] = (did, f)
                futs[rid] = (did, f)
                self.backlog.setdefault(did, []).append({"id": rid, "q": query, "k": k})
                self.backlog[did] = [i for i in self.backlog[did] if i["id"] in self.pending][-20:]
        for did in dids:
            self.loop.call_soon_threadsafe(self._wake, did)
        cf.wait([f for _, f in futs.values()], timeout=timeout)
        out = {}
        with self.lock:
            for rid, (did, f) in futs.items():
                self.pending.pop(rid, None)
                if f.done() and not f.cancelled():
                    out[did] = f.result()
        return out

    def deliver(self, did: str, rid: str, results: list) -> bool:
        with self.lock:
            p = self.pending.get(rid)
            if not p or p[0] != did or p[1].done():  # un appareil ne peut répondre qu'à SES demandes
                return False
            p[1].set_result(results)
            return True

    def drop(self, did: str) -> None:
        with self.lock:
            self.backlog.pop(did, None); self.active.pop(did, None); self.seen.pop(did, None)
            w = self.waiters.pop(did, None)
        if w is not None and self.loop is not None:
            self.loop.call_soon_threadsafe(lambda: w.done() or w.set_result(None))


hub = AgentHub()
