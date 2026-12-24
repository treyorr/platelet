// The sounds: dry, close and small. All of them are made here, from one second of noise and a few oscillators.
// `voice` only builds a graph, so that a test can render it in an OfflineAudioContext.
const CEILING = 0.12;  // -18.4 dBFS, whatever happens at once
const VOICES = 4;

export function output(ctx) {
  const bus = ctx.createGain(), limit = ctx.createWaveShaper();
  limit.curve = Float32Array.from({ length: 4097 }, (_, i) => CEILING * Math.tanh((i / 2048 - 1) / CEILING));
  bus.connect(limit).connect(ctx.destination);
  return bus;
}

const noises = new WeakMap();
function noise(ctx) {
  if (!noises.has(ctx)) {
    const buffer = ctx.createBuffer(1, ctx.sampleRate, ctx.sampleRate), data = buffer.getChannelData(0);
    for (let i = 0; i < data.length; i++) data[i] = Math.random() * 2 - 1;
    noises.set(ctx, buffer);
  }
  return noises.get(ctx);
}

/** Builds one sound at time `at` and returns its length in seconds. */
export function voice(ctx, bus, name, { pitch = 1, length = 1 } = {}, at = ctx.currentTime) {
  const near = (x, by) => x * (1 + (Math.random() * 2 - 1) * by);  // no two are quite the same
  const loud = near(1, 0.12), tune = pitch * near(1, 0.035);
  const envelope = (t, peak, seconds, attack = 0.0006) => {
    const gain = ctx.createGain();
    gain.gain.setValueAtTime(0, t);
    gain.gain.linearRampToValueAtTime(peak * loud, t + attack);
    gain.gain.exponentialRampToValueAtTime(0.0001, t + attack + seconds);
    gain.connect(bus);
    return gain;
  };
  const scrape = (t, type, frequency, q, peak, seconds) => {
    const source = ctx.createBufferSource(), filter = ctx.createBiquadFilter();
    source.buffer = noise(ctx);
    filter.type = type;
    filter.frequency.value = frequency;
    filter.Q.value = q;
    source.connect(filter).connect(envelope(t, peak, seconds));
    source.start(t, Math.random() * 0.8, seconds + 0.02);
  };
  const body = (t, type, from, to, peak, seconds, attack) => {
    const source = ctx.createOscillator();
    source.type = type;
    source.frequency.setValueAtTime(from, t);
    source.frequency.exponentialRampToValueAtTime(to, t + seconds * 0.4);
    source.connect(envelope(t, peak, seconds, attack));
    source.start(t);
    source.stop(t + seconds + 0.03);
  };
  const sounds = {
    tick() {  // a fingernail on a comb
      scrape(at, "bandpass", 3200 * tune, 1.6, 0.11, 0.012);
      body(at, "triangle", 1900 * tune, 1700 * tune, 0.022, 0.014);
      return 0.04;
    },
    relay() {  // two contacts close
      scrape(at, "bandpass", 2300 * tune, 1.2, 0.13, 0.009);
      scrape(at + 0.017, "bandpass", 1500 * tune, 1.4, 0.1, 0.012);
      body(at + 0.017, "sine", 330 * tune, 210 * tune, 0.045, 0.03);
      return 0.08;
    },
    knock() {  // a knuckle on wood
      scrape(at, "lowpass", 1800 * tune, 0.7, 0.08, 0.006);
      body(at, "sine", 620 * tune, 390 * tune, 0.085, 0.055);
      return 0.1;
    },
    thump() {  // a heart, heard through a wall
      const seconds = 0.2 * length;
      body(at, "sine", 104 * tune, 62 * tune, 0.1, seconds, 0.005);
      body(at, "sine", 208 * tune, 128 * tune, 0.035, seconds * 0.6, 0.005);
      return seconds + 0.05;
    },
    thread() {  // tension: it sticks and slips, faster and faster
      const seconds = 0.15 * length, source = ctx.createOscillator(), filter = ctx.createBiquadFilter(), gain = ctx.createGain();
      source.type = "sawtooth";
      source.frequency.setValueAtTime(48 * tune, at);
      source.frequency.exponentialRampToValueAtTime(190 * tune, at + seconds);
      filter.type = "bandpass";
      filter.Q.value = 5;
      filter.frequency.setValueAtTime(1500 * tune, at);
      filter.frequency.exponentialRampToValueAtTime(3100 * tune, at + seconds);
      gain.gain.setValueAtTime(0, at);
      gain.gain.linearRampToValueAtTime(0.16 * loud, at + seconds * 0.85);
      gain.gain.linearRampToValueAtTime(0, at + seconds);
      source.connect(filter).connect(gain).connect(bus);
      source.start(at);
      source.stop(at + seconds + 0.01);
      return seconds + 0.02;
    },
    snap() {  // the thread goes tight
      scrape(at, "highpass", 2600, 0.7, 0.09, 0.006);
      body(at, "sine", 1250 * tune, 820 * tune, 0.07, 0.022);
      return 0.05;
    },
  };
  return sounds[name]();
}

const stored = () => { try { return localStorage.getItem("platelet:sound"); } catch { return null; } };
let on = stored() !== "off", ctx, bus, playing = [], last = 0;

// The context is made inside a click or a key press, never before, so the browser has nothing to warn about.
function wake(event) {
  if (!on || !event.isTrusted || (navigator.userActivation && !navigator.userActivation.isActive)) return;
  ctx ??= new AudioContext({ latencyHint: "interactive" });
  bus ??= output(ctx);
  if (ctx.state !== "running") ctx.resume();
}
if (typeof document !== "undefined") for (const type of ["click", "keydown"]) document.addEventListener(type, wake, true);

/** Plays a sound in `after` seconds. `hover` sounds give way to everything else. */
export function play(name, options = {}, after = 0) {
  if (!on || !bus) return;
  const now = performance.now() / 1000, at = now + after;  // the page clock: the audio clock can move in large steps
  playing = playing.filter((sound) => sound.end > now);
  if (playing.filter((sound) => sound.at < at + 0.05 && sound.end > at).length >= VOICES) return;
  if (options.hover && (now - last < 0.055 || playing.length > 1)) return;
  if (options.hover) last = now;
  playing.push({ at, end: at + voice(ctx, bus, name, options, ctx.currentTime + after) });
}

export const isOn = () => on;
export function toggle() {
  on = !on;
  try { localStorage.setItem("platelet:sound", on ? "on" : "off"); } catch { /* private mode: it lasts for this visit */ }
  if (!on && bus) {  // at once, with everything that was still to come
    bus.disconnect();
    bus = undefined;
    playing = [];
    ctx.suspend();
  }
  if (on) {
    ctx ??= new AudioContext({ latencyHint: "interactive" });
    bus = output(ctx);
    ctx.resume();
  }
}
