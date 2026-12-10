"use strict";
// Capture request lifetimes are independent of game commands. This controller
// also runs in Node tests, so Stop/retry races can be checked without a browser.
(function (root, factory) {
  const CaptureControls = factory();
  if (typeof module === "object" && module.exports) module.exports = CaptureControls;
  else root.LeeroyCaptureControls = CaptureControls;
})(typeof window === "undefined" ? globalThis : window, () => {
  return class CaptureControls {
    constructor(request, changed = () => {}) {
      this.request = request; this.changed = changed;
      this.state = null; this.error = ""; this.message = "";
      this.capturing = false; this.configuring = false; this.stopping = false; this.autoIntent = null;
      this.captureID = 0; this.configID = 0; this.captureAbort = null; this.configAbort = null;
      this.retiredSessions = new Set();
      this.queuedConfig = null;
      this.waitingToStop = false;
    }
    emit() { this.changed(this); }
    receive(state) {
      if (state.session && this.retiredSessions.has(state.session)) return false;
      if (this.state?.session === state.session && (state.revision ?? 0) < (this.state?.revision ?? 0)) return false;
      if (this.state?.session === state.session && (state.version ?? 0) < (this.state?.version ?? 0)) return false;
      if (this.state?.session && this.state.session !== state.session) this.retiredSessions.add(this.state.session);
      this.state = state;
      if (this.waitingToStop && !state.busy && !state.auto?.enabled) { this.waitingToStop = false; this.message = "Captures stopped. Automatic capture is off."; }
      this.emit(); return true;
    }
    feedback(error = "", message = "") { this.error = error; this.message = message; this.emit(); }
    post(path, data, signal) {
      return this.request(path, { method: "POST", headers: { "Content-Type": "application/json", "X-Leeroy-Command": "1" }, body: JSON.stringify(data), ...(signal ? { signal } : {}) });
    }
    async capture(settings) {
      if (this.capturing || this.stopping) return null;
      const id = ++this.captureID, abort = new AbortController();
      this.captureAbort = abort; this.capturing = true; this.error = this.message = ""; this.emit();
      try {
        const image = await this.post("/api/captures", settings, AbortSignal.any([abort.signal, AbortSignal.timeout(100000)]));
        if (id !== this.captureID) return null;
        this.message = "Map snapshot saved."; return image;
      } catch (error) {
        if (id === this.captureID && !abort.signal.aborted) {
          if (error.status === 408 && /context cancel/i.test(error.message)) this.message = "Capture was stopped.";
          else this.error = `Capture failed: ${error.message}`;
        }
        return null;
      } finally {
        if (id === this.captureID) { this.capturing = false; this.captureAbort = null; this.emit(); }
      }
    }
    configure(settings) {
      if (this.stopping) return Promise.resolve(null);
      if (this.configuring) {
        this.queuedConfig?.resolve(null);
        const waiting = new Promise((resolve) => { this.queuedConfig = { settings, resolve }; });
        this.autoIntent = settings.enabled; this.emit(); return waiting;
      }
      return this.configureNow(settings);
    }
    async configureNow(settings) {
      const id = ++this.configID;
      this.configAbort?.abort();
      const abort = new AbortController(); this.configAbort = abort;
      this.configuring = true; this.autoIntent = settings.enabled; this.error = this.message = ""; this.emit();
      try {
        const data = { ...settings, revision: this.state?.revision, session: this.state?.session };
        const state = await this.post("/api/captures/auto", data, AbortSignal.any([abort.signal, AbortSignal.timeout(15000)]));
        if (id !== this.configID) return null;
        this.receive(state); return state;
      } catch (error) {
        if (id === this.configID && !abort.signal.aborted) {
          this.error = error.message;
          if (error.status === 409) { this.queuedConfig?.resolve(null); this.queuedConfig = null; }
          // Never retry an enable after a conflict: another caller may have
          // explicitly stopped captures. Adopt the server's current state.
          try { const state = await this.request("/api/captures"); if (id === this.configID) this.receive(state); } catch {}
        }
        return null;
      } finally {
        if (id === this.configID) {
          this.configuring = false; this.autoIntent = null; this.configAbort = null;
          const next = this.queuedConfig; this.queuedConfig = null;
          if (next && !this.stopping) this.configure(next.settings).then(next.resolve);
          else this.emit();
        }
      }
    }
    async stop() {
      const id = ++this.configID; ++this.captureID;
      this.queuedConfig?.resolve(null); this.queuedConfig = null;
      this.captureAbort?.abort(); this.configAbort?.abort();
      this.captureAbort = this.configAbort = null;
      this.capturing = this.configuring = false; this.stopping = true; this.autoIntent = false;
      this.waitingToStop = false;
      this.error = ""; this.message = "Stopping captures…"; this.emit();
      try {
        const state = await this.post("/api/captures/stop", {});
        if (id !== this.configID) return null;
        this.receive(state); this.waitingToStop = !!this.state?.busy;
        this.message = this.waitingToStop ? "Stopping after the current map section…" : "Captures stopped. Automatic capture is off.";
        return state;
      } catch (error) {
        if (id === this.configID) this.error = `Could not stop captures: ${error.message}`;
        return null;
      } finally {
        if (id === this.configID) { this.stopping = false; this.autoIntent = null; this.emit(); }
      }
    }
  };
});
