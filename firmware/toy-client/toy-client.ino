/*
 * Sentient toys — thin Atom client (same firmware on Dyno, Sage, Penny)
 * ---------------------------------------------------------------------
 * The brain is off-board; this sketch only moves bytes:
 *   ears  : mic 16 kHz mono int16 -> UDP packets to the brain (port 5005)
 *   eyes  : GET  /capture  -> one QVGA JPEG (brain polls 1–2 fps)
 *   mouth : POST /play[?fmt=ulaw&rate=16000] -> mono audio, int16 LE PCM (default) or
 *           8-bit G.711 mu-law (half the bytes); replies when playback is done
 *   other : GET  /status   -> one-line JSON (incl. codec repair counters, clip count)
 *   clips : PUT  /clip?name=N  (8-bit mu-law, 16 kHz) stores a clip in flash (LittleFS, ~1.5 MB)
 *           POST /playclip?name=N plays it (blocking, like /play); GET /clips lists; POST /clipclear
 *           button click with no brain reachable plays the "hello" clip
 *   volume: POST /volume?v=0..255 sets the speaker volume (0 = silent), saved in NVS across reboots
 *   mic   : POST /mic?pga=0..10&vol=0..255&hpf=0..255&ch=0..2&sh=-4..6[&save=1] sets the mic gain staging (3.10)
 *           button click / hold -> "BTN click" / "BTN hold" over UDP
 * IMU:    BMI270 motion events (imu_events.h) -> "IMU <sleep|woken|tossed|shaken|rocked|dropped|spun|upside_down>" over UDP,
 *         and the toy plays its own flash clip "imu_<event>" at once (snore loops softly while it lies still).
 *         Brain "CALIB" -> learn the upright pose (2 s still); saved in NVS "imu". HELLO carries imu=0|1|2 (none|provisional|calibrated).
 * The brain tells toys apart by MAC address, so all three Atoms run this
 * exact binary.
 *
 * Discovery: the Atom broadcasts "HELLO <mac> cam=<0|1> mic=<0|1> spk=<0|1>"
 * to UDP 5005 every 3 s. The brain answers "ACK" to UDP 5006, and mic
 * packets then go unicast to whoever sent the last ACK.
 * OTA:    POST /update with header X-OTA-Token (OTA_TOKEN in secrets.h) and the .ino.bin as the body; the Atom
 *         writes the spare app slot, verifies it, replies, and reboots. tools/ota.py does this for all Atoms.
 * Timing/control over UDP: brain "SYNC <n>" -> Atom "SYNCR <n> <us>" (esp_timer microseconds, for clock offset);
 * Atom sends "PLAYING <us>" stamped at the estimated first I2S sample (queue time + one DMA buffer) and "PLAYED <us>" when it ends;
 * brain "STOP" cuts playback at once (barge-in).
 * Mic packet: 'M' + uint16 seq (LE) + 320 int16 samples (20 ms) = 643 bytes.
 *
 * Half-duplex by hardware (mic and speaker share the ES8311): while /play
 * audio is playing, the mic is off and no mic packets are sent.
 *
 * Arduino IDE: board M5AtomS3R, PSRAM "OPI PSRAM", USB CDC On Boot Enabled,
 * library M5Unified. Serial 115200.
 * Upload trouble? Hold reset ~2 s until the green LED lights = download mode.
 */

#include <M5Unified.h>
#include <WiFi.h>
#include <WiFiUdp.h>
#include <Preferences.h>
#include <driver/i2s_std.h>
#include <Wire.h>
#include <esp_camera.h>
#include <esp_http_server.h>
#include <esp_mac.h>
#include <esp_timer.h>
#include <Update.h>
#include <LittleFS.h>
#include <atomic>
#include <vector>
#include "img_converters.h"
#include "imu_events.h"

struct Reg { uint8_t addr, reg, val; };   // I2C register (defined early: Arduino auto-prototypes use it)

// ---------- Wi-Fi: secrets.h (git-ignored; copy secrets.example.h) ----------
struct WifiCred { const char* ssid; const char* pass; int channel = 0; };  // channel pins one of several same-named APs
#include "secrets.h"
static constexpr uint16_t BRAIN_PORT = 5005;
static constexpr uint16_t ATOM_PORT  = 5006;
static constexpr const char* FW_VERSION = "toy-client-3.15";

// ---------- GC0308 camera pins — AtomS3R-CAM ----------
#define CAM_SIOD   12
#define CAM_SIOC    9
#define CAM_VSYNC  10
#define CAM_HREF   14
#define CAM_XCLK   21
#define CAM_PCLK   40
#define CAM_Y2      3
#define CAM_Y3     42
#define CAM_Y4     46
#define CAM_Y5     48
#define CAM_Y6      4
#define CAM_Y7     17
#define CAM_Y8     11
#define CAM_Y9     13
#define CAM_POWER  18   // camera power enable, ACTIVE LOW

// ---------- audio ----------
static constexpr uint32_t SAMPLE_RATE  = 16000;
static constexpr size_t   FRAME        = 320;            // 20 ms
static constexpr size_t   RING         = 8;
static constexpr size_t   PLAY_MAX     = SAMPLE_RATE * 30; // 30 s of speech
static int16_t* mic_ring   = nullptr;        // RING slots of FRAME stereo pairs, straight from the codec
// 3.10: mic gain staging, settable at run time (POST /mic) and kept in NVS "toy". Up to 3.9 all the gain was digital
// (codec volume +32 dB on an amplifier at 0 dB), which lifts the converter's own noise with the voice.
static uint8_t  mic_pga = 8;      // codec analog amplifier, 0..10 = 0..30 dB in 3 dB steps (3.9: 0)
static uint8_t  mic_vol = 0xCF;   // codec digital volume, 0xBF = 0 dB, 0.5 dB a step (3.9: 0xFF = +32 dB). 24 dB moved to the amplifier.
static uint8_t  mic_hpf = 0x64;   // codec register 0x1C: rumble filter (3.9: 0x6A, which let 10 dB more through below 150 Hz)
static uint8_t  mic_ch  = 0;      // 0 = left slot, 1 = right slot, 2 = mean of both. Measured: both slots carry the same samples.
static int8_t   mic_sh  = -1;     // output = value * 2^mic_sh; -1 keeps the loudness the brain was tuned on
static size_t   ring_idx   = 0;
static size_t   frames_rec = 0;
static uint16_t mic_seq    = 0;
// 3.7: every mic frame carries the esp_timer time its first sample was captured, and `mic_seq` follows that time, so audio the
// ring dropped while udp.endPacket() blocked shows up as a seq gap (it used to vanish: the frame count kept counting).
static int64_t  ring_ts[RING];             // capture time (us) of the first sample of each ring slot
static int64_t  chain_ts       = 0;        // start of the most recently queued slot
static bool     chain_ok       = false;    // false until the first slot after mic_on()
static int64_t  last_sent_ts   = 0;        // capture time of the last frame sent (0 = none yet)
static constexpr int64_t FRAME_US = 20000;

static int16_t*        play_buf     = nullptr;
static volatile size_t play_len     = 0;      // samples
static volatile bool   play_pending = false;
static volatile bool   playing      = false;
static std::atomic<bool> rx_busy{false};          // /play upload in progress: stop mic UDP so it doesn't eat airtime
static std::atomic<bool> local_claim{false};      // the IMU task is filling play_buf with one of the toy's own clips
static volatile bool   imu_snoring  = false;      // the clip now playing is a soft snore (the brain's speech may cut it)
static volatile bool   imu_stop_req = false;      // httpd asks the loop task to stop that snore
// 3.15: power saving (POST /power?save=1|0, or a click wakes it): mic, speaker and camera off, no mic UDP, CPU 80 MHz, WiFi
// modem sleep. The toy stays on WiFi and keeps saying hello, so the brain still sees it and can wake it. Not kept over a reboot.
static volatile bool   eco = false;
static volatile int    eco_req = -1;              // httpd asks the loop task to enter (1) or leave (0) power saving
static volatile uint32_t play_rate  = SAMPLE_RATE;

static WiFiUDP udp;
static IPAddress brain_ip;
static bool      brain_known = false;
static uint32_t  last_hello = 0;
static uint32_t  last_ack   = 0;
static char      mac_str[18];

static bool cam_ok = false;
static int  cam_port = -1;
static esp_err_t cam_err = ESP_OK;   // the last esp_camera_init result (shown in /capture errors)
static bool cam_cold = false;        // set once the camera has been powered off: the next power-up waits longer
static Preferences prefs;
static int imu_state();   // defined with the IMU code below (status_handler comes first)

// ---------- camera ----------
static bool init_camera_on(int port) {
  pinMode(CAM_POWER, OUTPUT);
  digitalWrite(CAM_POWER, LOW);
  delay(cam_cold ? 500 : 50);   // after a real power cut the GC0308 needs far longer than 50 ms before it answers on SCCB

  camera_config_t c = {};
  c.ledc_channel = LEDC_CHANNEL_0;
  c.ledc_timer   = LEDC_TIMER_0;
  c.pin_d0 = CAM_Y2; c.pin_d1 = CAM_Y3; c.pin_d2 = CAM_Y4; c.pin_d3 = CAM_Y5;
  c.pin_d4 = CAM_Y6; c.pin_d5 = CAM_Y7; c.pin_d6 = CAM_Y8; c.pin_d7 = CAM_Y9;
  c.pin_xclk  = CAM_XCLK;  c.pin_pclk = CAM_PCLK;
  c.pin_vsync = CAM_VSYNC; c.pin_href = CAM_HREF;
  // esp32-camera is built with SCCB on I2C port 1 when given its own pins, but
  // port 1 is the ES8311 codec's bus (M5Unified) — the mic goes silent. So we
  // open port 0 (Wire) on the camera's pins and hand the camera that bus.
  if (port == 0) {
    Wire.end();
    Wire.begin(CAM_SIOD, CAM_SIOC, 100000);
    c.pin_sccb_sda = -1; c.pin_sccb_scl = -1;
  } else {
    c.pin_sccb_sda = CAM_SIOD; c.pin_sccb_scl = CAM_SIOC;
  }
  c.pin_pwdn = -1; c.pin_reset = -1;
  c.sccb_i2c_port = port;
  c.xclk_freq_hz = 10000000;   // 20 MHz gave torn frames (FB-SIZE mismatch) under Wi-Fi load
  c.pixel_format = PIXFORMAT_RGB565;  // GC0308 has no JPEG encoder: capture RGB565, encode in /capture
  c.frame_size   = FRAMESIZE_QVGA;    // 320x240: plenty for faces/tags, light on Wi-Fi
  c.fb_count     = 2;
  c.fb_location  = CAMERA_FB_IN_PSRAM;
  c.grab_mode    = CAMERA_GRAB_LATEST;

  esp_err_t err = esp_camera_init(&c);
  cam_err = err;
  if (err != ESP_OK) {
    Serial.printf("Camera init FAILED on SCCB port %d: 0x%x\n", port, err);
    esp_camera_deinit();
    return false;
  }
  Serial.printf("Camera init OK (SCCB port %d)\n", port);
  cam_port = port;
  return true;
}

// 3.14: G18 (camera power) also lights the Atom's power LED, so the camera is powered only to take pictures: it wakes on a
// /capture, lets auto-exposure settle, and powers down (LED dark) after CAM_IDLE_MS without one. Only for a camera on SCCB
// port 0; on port 1 it shares the codec's I2C bus, and re-initialising it there could silence the mic, so it stays on.
static SemaphoreHandle_t cam_mu = nullptr;
static bool     cam_powered = false;
static uint32_t cam_last_ms = 0;
static constexpr uint32_t CAM_IDLE_MS = 15000;
static constexpr int      CAM_SETTLE_FRAMES = 6;

static inline bool cam_can_sleep() { return cam_ok && cam_port == 0; }

static void cam_power_off() {   // caller holds cam_mu
  if (!cam_powered || !cam_can_sleep()) return;
  esp_camera_deinit();
  digitalWrite(CAM_POWER, HIGH);
  cam_powered = false;
  cam_cold = true;
  Serial.println("Camera powered off");
}

static bool cam_power_on() {    // caller holds cam_mu
  if (cam_powered) return true;
  if (!init_camera_on(cam_port)) { digitalWrite(CAM_POWER, HIGH); return false; }
  cam_powered = true;
  for (int i = 0; i < CAM_SETTLE_FRAMES; ++i) {   // the first frames after power-up are dark while exposure settles
    camera_fb_t* f = esp_camera_fb_get();
    if (f) esp_camera_fb_return(f);
  }
  return true;
}

static void cam_idle_check() {
  if (!cam_mu || !cam_powered || !cam_can_sleep() || millis() - cam_last_ms < CAM_IDLE_MS) return;
  if (xSemaphoreTake(cam_mu, 0) != pdTRUE) return;
  if (millis() - cam_last_ms >= CAM_IDLE_MS) cam_power_off();
  xSemaphoreGive(cam_mu);
}

static inline int16_t ulaw_decode(uint8_t u);

// ---------- Voice Base codec health ----------
// M5Unified re-sends the ES8311 (and PI4IOE amp-enable) settings over I2C on every mic<->speaker
// switch and ignores failures. A marginal Atom<->base contact then leaves the codec half set up:
// silent or garbled speech, or a mic that reads zeros. Read the key registers back and re-send.
static const Reg SPK_WRITE[] = {{0x18,0x00,0x80},{0x18,0x01,0xB5},{0x18,0x02,0x18},{0x18,0x0D,0x01},
                                {0x18,0x12,0x00},{0x18,0x13,0x10},{0x18,0x32,0xFF},{0x18,0x37,0x08}};
static const Reg SPK_CHECK[] = {{0x18,0x0D,0x01},{0x18,0x12,0x00},{0x18,0x13,0x10},{0x18,0x32,0xFF}};
static const Reg AMP_WRITE[] = {{0x43,0x03,0xFF},{0x43,0x07,0x00},{0x43,0x0B,0x00},{0x43,0x05,0xFF}};
static const Reg AMP_CHECK[] = {{0x43,0x05,0xFF}};
static Reg MIC_WRITE[] = {{0x18,0x00,0x80},{0x18,0x01,0xBA},{0x18,0x02,0x18},{0x18,0x0D,0x01},
                          {0x18,0x0E,0x02},{0x18,0x14,0x10},{0x18,0x17,0xFF},{0x18,0x1C,0x6A}};
static Reg MIC_CHECK[] = {{0x18,0x0D,0x01},{0x18,0x0E,0x02},{0x18,0x14,0x10},{0x18,0x17,0xFF}};
static uint16_t spk_fix = 0, spk_fail = 0, mic_fix = 0, mic_fail = 0;
static bool has_amp_expander = false;   // newer Voice/Echo Base revision (PI4IOE at 0x43)
#define NREGS(a) (sizeof(a) / sizeof(a[0]))

static bool regs_ok(const Reg* r, size_t n) {
  m5gfx::i2c::i2c_temporary_switcher_t sw(1, GPIO_NUM_38, GPIO_NUM_39);
  bool ok = true;
  for (size_t i = 0; i < n && ok; ++i) {
    auto v = m5gfx::i2c::readRegister8(1, r[i].addr, r[i].reg, 100000);
    ok = v.has_value() && v.value() == r[i].val;
  }
  sw.restore();
  return ok;
}

static void regs_write(const Reg* r, size_t n) {
  m5gfx::i2c::i2c_temporary_switcher_t sw(1, GPIO_NUM_38, GPIO_NUM_39);
  for (size_t i = 0; i < n; ++i) m5gfx::i2c::writeRegister8(1, r[i].addr, r[i].reg, r[i].val, 0, 100000);
  sw.restore();
}

// True if the settings are (now) correct; counts repairs and failures.
static bool ensure_regs(const Reg* chk, size_t nchk, const Reg* wr, size_t nwr,
                        uint16_t& fixed, uint16_t& failed, const char* what) {
  if (regs_ok(chk, nchk)) return true;
  for (int i = 0; i < 3; ++i) {
    regs_write(wr, nwr);
    delay(2);
    if (regs_ok(chk, nchk)) { ++fixed; Serial.printf("%s settings re-sent (repair #%u)\n", what, fixed); return true; }
  }
  ++failed;
  Serial.printf("%s settings FAILED after 3 retries (#%u)\n", what, failed);
  return false;
}

static void ensure_speaker() {
  ensure_regs(SPK_CHECK, NREGS(SPK_CHECK), SPK_WRITE, NREGS(SPK_WRITE), spk_fix, spk_fail, "Speaker");
  if (has_amp_expander)
    ensure_regs(AMP_CHECK, NREGS(AMP_CHECK), AMP_WRITE, NREGS(AMP_WRITE), spk_fix, spk_fail, "Amp");
}

// M5Unified writes its own gain (amplifier 0 dB, volume +32 dB) on every Mic.begin(); ours go on top.
static void mic_gain_apply() {
  MIC_WRITE[5].val = MIC_CHECK[2].val = 0x10 | (mic_pga > 10 ? 10 : mic_pga);
  MIC_WRITE[6].val = MIC_CHECK[3].val = mic_vol;
  MIC_WRITE[7].val = mic_hpf;
  regs_write(&MIC_WRITE[5], 3);
}

static void ensure_mic() {
  ensure_regs(MIC_CHECK, NREGS(MIC_CHECK), MIC_WRITE, NREGS(MIC_WRITE), mic_fix, mic_fail, "Mic");
}

// ---------- clip storage (LittleFS on the 1.5 MB "spiffs" partition) ----------
static bool fs_ok = false;
static uint8_t spk_volume = 200;          // speaker volume 0..255 (0 = muted); persisted in NVS "toy/vol"

static bool clip_name_ok(const char* n) {
  size_t len = strlen(n);
  if (len == 0 || len > 40) return false;
  for (size_t i = 0; i < len; ++i)
    if (!(isalnum((unsigned char)n[i]) || n[i] == '_' || n[i] == '-')) return false;
  return true;
}

// 3.8: cached. Scanning the directory on every HELLO (every 3 s) took ~250 ms with 36 clips on flash and starved the mic loop.
static volatile int clip_n_cache = -1;
static int clip_count() {
  if (!fs_ok) return 0;
  if (clip_n_cache >= 0) return clip_n_cache;
  int n = 0;
  File d = LittleFS.open("/clips");
  for (File f = d.openNextFile(); f; f = d.openNextFile()) ++n;
  return clip_n_cache = n;
}

// Loads /clips/<name>.ul (mu-law) into play_buf; returns samples (0 = missing).
static size_t load_clip(const char* name) {
  if (!fs_ok || !clip_name_ok(name)) return 0;
  char path[64];
  snprintf(path, sizeof(path), "/clips/%s.ul", name);
  File f = LittleFS.open(path, "r");
  if (!f) return 0;
  size_t got = 0;
  static uint8_t chunk[1024];
  while (got < PLAY_MAX) {
    int r = f.read(chunk, sizeof(chunk));
    if (r <= 0) break;
    for (int i = 0; i < r && got < PLAY_MAX; ++i) play_buf[got++] = ulaw_decode(chunk[i]);
  }
  f.close();
  return got;
}

// ---------- HTTP ----------
static esp_err_t capture_handler(httpd_req_t* req) {
  if (!cam_ok) { httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "no camera"); return ESP_FAIL; }
  xSemaphoreTake(cam_mu, portMAX_DELAY);
  cam_last_ms = millis();
  if (!cam_power_on()) {
    xSemaphoreGive(cam_mu);
    char m[48];
    snprintf(m, sizeof(m), "camera power-up 0x%x", (unsigned)cam_err);
    httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, m);
    return ESP_FAIL;
  }
  camera_fb_t* fb = esp_camera_fb_get();
  uint8_t* jpg = nullptr;
  size_t jpg_len = 0;
  bool ok = fb && frame2jpg(fb, 80, &jpg, &jpg_len);
  if (fb) esp_camera_fb_return(fb);
  cam_last_ms = millis();
  xSemaphoreGive(cam_mu);
  if (!fb) { httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "fb"); return ESP_FAIL; }
  if (!ok) { httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "jpeg"); return ESP_FAIL; }
  httpd_resp_set_type(req, "image/jpeg");
  esp_err_t res = httpd_resp_send(req, (const char*)jpg, jpg_len);
  free(jpg);
  return res;
}

static inline int16_t ulaw_decode(uint8_t u) {
  u = ~u;
  int t = ((u & 0x0F) << 3) + 0x84;
  t <<= (u & 0x70) >> 4;
  return (u & 0x80) ? (0x84 - t) : (t - 0x84);
}

static int query_int(httpd_req_t* req, const char* key, int dflt) {
  char q[64], v[16];
  if (httpd_req_get_url_query_str(req, q, sizeof(q)) == ESP_OK && httpd_query_key_value(q, key, v, sizeof(v)) == ESP_OK)
    return atoi(v);
  return dflt;
}

static bool query_is(httpd_req_t* req, const char* key, const char* want) {
  char q[64], v[16];
  return httpd_req_get_url_query_str(req, q, sizeof(q)) == ESP_OK &&
         httpd_query_key_value(q, key, v, sizeof(v)) == ESP_OK && strcmp(v, want) == 0;
}

// Queue play_buf[0..got) for loop(), wait until the speaker is done, then reply.
static esp_err_t play_and_reply(httpd_req_t* req, size_t got, uint32_t rate, bool started = false) {
  if (!started) {
    play_len = got;
    play_rate = rate;
    play_pending = true;                     // loop() picks it up (mic/speaker switch stays on one task)
  }
  uint32_t limit = millis() + play_len * 1000 / rate + 5000;
  while ((play_pending || playing) && millis() < limit) delay(5);
  rx_busy = false;
  char msg[32];
  snprintf(msg, sizeof(msg), "OK %u ms", (unsigned)(play_len * 1000 / rate));
  httpd_resp_set_type(req, "text/plain");
  return httpd_resp_send(req, msg, strlen(msg));
}

// Blocking by design: waits for any line already playing, plays this one, and
// replies only when the speaker is done — the brain unmutes mics on our reply.
// Claims play_buf for an upload: waits for playback to finish, then takes rx_busy while the loop task's own-clip claim
// (local_claim) is clear. Both sides use seq_cst atomics, so exactly one of them can write the buffer.
static void take_buf() {
  uint32_t t0 = millis();
  if (imu_snoring) imu_stop_req = true;   // a snore must not hold up the brain's speech
  for (;;) {
    while ((play_pending || playing || local_claim.load()) && millis() - t0 < 30000) delay(10);
    rx_busy.store(true);
    if (!local_claim.load() || millis() - t0 >= 30000) return;
    rx_busy.store(false);                 // the loop task grabbed it in the same instant: wait again
  }
}

static esp_err_t play_handler(httpd_req_t* req) {
  if (eco) { httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "power saving"); return ESP_FAIL; }
  take_buf();
  const bool ulaw = query_is(req, "fmt", "ulaw");
  const uint32_t rate = query_int(req, "rate", SAMPLE_RATE);
  const size_t bps = ulaw ? 1 : 2;                       // bytes per sample on the wire
  size_t samples = req->content_len / bps;
  if (samples > PLAY_MAX) samples = PLAY_MAX;
  size_t got = 0;                                        // samples stored
  static uint8_t chunk[1024];                            // static: keeps the httpd task stack small
  size_t total = 0;                                      // bytes read
  // 3.13: lead=<ms> plays the line once that much has arrived; the rest keeps arriving while it plays (WiFi brings it more than
  // 10x faster than it is spoken). Waiting for the whole upload cost ~200 ms before the first word (live Dec 5). What has not
  // arrived yet is silence, so a stalled network gives a gap, never old audio.
  const uint32_t lead_ms = query_int(req, "lead", 0);
  const size_t lead = lead_ms ? (size_t)((uint64_t)rate * lead_ms / 1000) : 0;
  bool started = false;
  while (total < req->content_len) {
    size_t want = req->content_len - total;
    if (want > sizeof(chunk)) want = sizeof(chunk);
    if (!ulaw && want % 2) want -= 1;
    if (want == 0) want = 1;
    int r = httpd_req_recv(req, (char*)chunk, want);
    if (r == HTTPD_SOCK_ERR_TIMEOUT) continue;
    if (r <= 0) {
      if (started) { uint32_t lim = millis() + 35000; while ((play_pending || playing) && millis() < lim) delay(5); }   // the rest is silence
      rx_busy = false; httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "recv"); return ESP_FAIL;
    }
    total += r;
    if (ulaw) {
      for (int i = 0; i < r && got < samples; ++i) play_buf[got++] = ulaw_decode(chunk[i]);
    } else {
      for (int i = 0; i + 1 < r && got < samples; i += 2) play_buf[got++] = (int16_t)(chunk[i] | (chunk[i + 1] << 8));
    }
    if (lead && !started && got >= lead && got < samples) {
      memset(play_buf + got, 0, (samples - got) * sizeof(int16_t));
      play_len = samples;
      play_rate = rate;
      play_pending = true;                               // loop() starts the speaker while the rest arrives
      started = true;
    }
  }
  if (started) return play_and_reply(req, samples, rate, true);
  return play_and_reply(req, got, rate);
}

static esp_err_t clip_put_handler(httpd_req_t* req) {
  char name[48] = {0}, q[64];
  if (httpd_req_get_url_query_str(req, q, sizeof(q)) != ESP_OK || httpd_query_key_value(q, "name", name, sizeof(name)) != ESP_OK
      || !clip_name_ok(name) || !fs_ok || req->content_len > PLAY_MAX) {
    httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "name/size/fs");
    return ESP_FAIL;
  }
  char path[64];
  snprintf(path, sizeof(path), "/clips/%s.ul", name);
  clip_n_cache = -1;
  File f = LittleFS.open(path, "w");
  if (!f) { httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "open"); return ESP_FAIL; }
  static uint8_t chunk[1024];
  size_t total = 0;
  bool ok = true;
  while (total < req->content_len) {
    size_t want = req->content_len - total;
    int r = httpd_req_recv(req, (char*)chunk, want > sizeof(chunk) ? sizeof(chunk) : want);
    if (r == HTTPD_SOCK_ERR_TIMEOUT) continue;
    if (r <= 0) { ok = false; break; }
    if (f.write(chunk, r) != (size_t)r) { ok = false; break; }   // flash full
    total += r;
  }
  f.close();
  clip_n_cache = -1;
  if (!ok) { LittleFS.remove(path); httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "write"); return ESP_FAIL; }
  char msg[48];
  snprintf(msg, sizeof(msg), "OK %u bytes", (unsigned)total);
  return httpd_resp_send(req, msg, strlen(msg));
}

static esp_err_t clip_play_handler(httpd_req_t* req) {
  if (eco) { httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "power saving"); return ESP_FAIL; }
  char name[48] = {0}, q[64];
  if (httpd_req_get_url_query_str(req, q, sizeof(q)) != ESP_OK || httpd_query_key_value(q, "name", name, sizeof(name)) != ESP_OK) {
    httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "name");
    return ESP_FAIL;
  }
  take_buf();
  size_t got = load_clip(name);
  if (!got) { rx_busy = false; httpd_resp_send_err(req, HTTPD_404_NOT_FOUND, "no such clip"); return ESP_FAIL; }
  return play_and_reply(req, got, SAMPLE_RATE);
}

// POST /mic?pga=0..10&vol=0..255&hpf=0..255&ch=0..2&sh=-4..6[&save=1] : any subset; applied at once, kept over a reboot with save=1.
static esp_err_t mic_handler(httpd_req_t* req) {
  int v;
  if ((v = query_int(req, "pga", -1)) >= 0 && v <= 10)  mic_pga = v;
  if ((v = query_int(req, "vol", -1)) >= 0 && v <= 255) mic_vol = v;
  if ((v = query_int(req, "hpf", -1)) >= 0 && v <= 255) mic_hpf = v;
  if ((v = query_int(req, "ch", -1)) >= 0 && v <= 2)    mic_ch = v;
  if ((v = query_int(req, "sh", -99)) >= -4 && v <= 6)  mic_sh = v;
  if (M5.Mic.isEnabled() && !playing) mic_gain_apply();
  if (query_int(req, "save", 0) == 1) {
    Preferences vp;
    vp.begin("toy", false);
    vp.putUChar("mpga", mic_pga); vp.putUChar("mvol", mic_vol); vp.putUChar("mhpf", mic_hpf);
    vp.putUChar("mch", mic_ch);   vp.putChar("msh", mic_sh);
    vp.end();
  }
  char msg[64];
  snprintf(msg, sizeof(msg), "OK pga %u vol %u hpf %u ch %u sh %d", mic_pga, mic_vol, mic_hpf, mic_ch, mic_sh);
  return httpd_resp_send(req, msg, strlen(msg));
}

// 3.11-probe: POST /reg?addr=0x18&reg=0x44[&val=0x58] : raw codec I2C access (read back after a write; no val = read only).
static esp_err_t reg_handler(httpd_req_t* req) {
  char q[96], a[12], r[12], v[12];
  if (httpd_req_get_url_query_str(req, q, sizeof(q)) != ESP_OK || httpd_query_key_value(q, "addr", a, sizeof(a)) != ESP_OK ||
      httpd_query_key_value(q, "reg", r, sizeof(r)) != ESP_OK) {
    httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "addr reg [val]");
    return ESP_FAIL;
  }
  uint8_t ad = strtol(a, nullptr, 0), rg = strtol(r, nullptr, 0);
  bool wr = httpd_query_key_value(q, "val", v, sizeof(v)) == ESP_OK;
  m5gfx::i2c::i2c_temporary_switcher_t sw(1, GPIO_NUM_38, GPIO_NUM_39);
  if (wr) m5gfx::i2c::writeRegister8(1, ad, rg, (uint8_t)strtol(v, nullptr, 0), 0, 100000);
  auto rb = m5gfx::i2c::readRegister8(1, ad, rg, 100000);
  sw.restore();
  char msg[48];
  if (rb.has_value()) snprintf(msg, sizeof(msg), "OK 0x%02X[0x%02X]=0x%02X", ad, rg, rb.value());
  else snprintf(msg, sizeof(msg), "READ FAILED");
  return httpd_resp_send(req, msg, strlen(msg));
}

// 3.11-probe: full-duplex loopback probe. POST /loopprobe?secs=1..6&vol=0..255&clip=NAME runs on the loop task (so it never races
// the mic): M5's mic and speaker are stopped, one TX+RX I2S pair runs on the codec's port, the clip is played through it with the
// ES8311 reg 0x44 loopback on, and L (mic), R (DAC tap) and X (the words written to the DAC) are captured.
// GET /loopdump returns them as interleaved int16 L,R,X at 16 kHz. Always ends with the normal mic restored.
static volatile bool lp_req = false, lp_done = true;
static int       lp_secs = 5, lp_vol = 100;
static int16_t*  lp_buf = nullptr;            // PSRAM: frames * 3 int16 (L, R, X)
static size_t    lp_frames = 0;
static char      lp_info[400] = "none";

static esp_err_t loopprobe_handler(httpd_req_t* req) {
  char name[48] = "hello";
  char q[96], v[48];
  if (httpd_req_get_url_query_str(req, q, sizeof(q)) == ESP_OK && httpd_query_key_value(q, "clip", v, sizeof(v)) == ESP_OK) strlcpy(name, v, sizeof(name));
  int secs = query_int(req, "secs", 5), vol = query_int(req, "vol", 100);
  if (secs < 1 || secs > 6 || vol < 0 || vol > 255 || !lp_done) { httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "secs=1..6 vol=0..255 (or busy)"); return ESP_FAIL; }
  take_buf();
  size_t got = load_clip(name);
  if (!got) { rx_busy = false; httpd_resp_send_err(req, HTTPD_404_NOT_FOUND, "no such clip"); return ESP_FAIL; }
  play_len = got;
  lp_secs = secs; lp_vol = vol; lp_done = false; lp_req = true;
  uint32_t limit = millis() + (secs + 12) * 1000;
  while (!lp_done && millis() < limit) delay(10);
  rx_busy = false;
  httpd_resp_set_type(req, "text/plain");
  return httpd_resp_send(req, lp_info, strlen(lp_info));
}

static esp_err_t loopdump_handler(httpd_req_t* req) {
  if (!lp_buf || !lp_frames) { httpd_resp_send_err(req, HTTPD_404_NOT_FOUND, "no probe"); return ESP_FAIL; }
  httpd_resp_set_type(req, "application/octet-stream");
  size_t total = lp_frames * 3 * 2, off = 0;
  while (off < total) {
    size_t n = total - off < 8192 ? total - off : 8192;
    if (httpd_resp_send_chunk(req, (const char*)lp_buf + off, n) != ESP_OK) return ESP_FAIL;
    off += n;
  }
  return httpd_resp_send_chunk(req, nullptr, 0);
}

static esp_err_t volume_handler(httpd_req_t* req) {
  int v = query_int(req, "v", -1);
  if (v < 0 || v > 255) { httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "v=0..255"); return ESP_FAIL; }
  spk_volume = (uint8_t)v;
  M5.Speaker.setVolume(spk_volume);
  Preferences vp;
  vp.begin("toy", false);
  vp.putUChar("vol", spk_volume);
  vp.end();
  char msg[24];
  snprintf(msg, sizeof(msg), "OK vol %u", spk_volume);
  return httpd_resp_send(req, msg, strlen(msg));
}

static esp_err_t clips_handler(httpd_req_t* req) {
  String js = "{\"fs\":" + String(fs_ok ? 1 : 0);
  if (fs_ok) {
    js += ",\"total\":" + String((unsigned)LittleFS.totalBytes()) + ",\"used\":" + String((unsigned)LittleFS.usedBytes()) + ",\"clips\":{";
    File d = LittleFS.open("/clips");
    bool first = true;
    for (File f = d.openNextFile(); f; f = d.openNextFile()) {
      String n = f.name();
      if (n.endsWith(".ul")) n = n.substring(0, n.length() - 3);
      js += (first ? "\"" : ",\"") + n + "\":" + String((unsigned)f.size());
      first = false;
    }
    js += "}";
  }
  js += "}";
  httpd_resp_set_type(req, "application/json");
  return httpd_resp_send(req, js.c_str(), js.length());
}

static esp_err_t clip_clear_handler(httpd_req_t* req) {
  int n = 0;
  if (fs_ok) {
    File d = LittleFS.open("/clips");
    std::vector<String> paths;   // heap, not the httpd stack
    for (File f = d.openNextFile(); f; f = d.openNextFile()) paths.push_back(String("/clips/") + f.name());
    clip_n_cache = -1;
    for (auto& path : paths) LittleFS.remove(path);
    clip_n_cache = -1;
    n = paths.size();
  }
  char msg[32];
  snprintf(msg, sizeof(msg), "OK removed %d", n);
  return httpd_resp_send(req, msg, strlen(msg));
}

static esp_err_t status_handler(httpd_req_t* req) {
  char js[448];
  snprintf(js, sizeof(js),
           "{\"mac\":\"%s\",\"fw\":\"%s\",\"cam\":%d,\"cam_port\":%d,\"cam_on\":%d,\"mic\":%d,\"spk\":%d,\"playing\":%d,\"rssi\":%d,"
           "\"spk_fix\":%u,\"spk_fail\":%u,\"mic_fix\":%u,\"mic_fail\":%u,\"amp\":%d,\"clips\":%d,\"vol\":%u,\"imu\":%d,\"mic_gain\":[%u,%u,%u,%u,%d],\"eco\":%d}",
           mac_str, FW_VERSION, cam_ok, cam_port, (int)cam_powered, M5.Mic.isEnabled(), M5.Speaker.isEnabled(),
           (int)(playing || play_pending), WiFi.RSSI(), spk_fix, spk_fail, mic_fix, mic_fail, has_amp_expander, clip_count(), spk_volume, imu_state(), mic_pga, mic_vol, mic_hpf, mic_ch, mic_sh, (int)eco);
  httpd_resp_set_type(req, "application/json");
  return httpd_resp_send(req, js, strlen(js));
}

// ---------- OTA: POST /update, body = firmware .bin ----------
static esp_err_t power_handler(httpd_req_t* req) {
  int v = query_int(req, "save", -1);
  if (v == 0 || v == 1) eco_req = v;                     // loop() switches: the audio drivers belong to that task
  char msg[24];
  snprintf(msg, sizeof(msg), "OK eco %d", v == 0 || v == 1 ? v : (int)eco);
  return httpd_resp_send(req, msg, strlen(msg));
}

static volatile bool ota_reboot = false;

static esp_err_t update_handler(httpd_req_t* req) {
#ifndef OTA_TOKEN
  httpd_resp_send_err(req, HTTPD_403_FORBIDDEN, "OTA disabled (no OTA_TOKEN in secrets.h)");
  return ESP_FAIL;
#else
  char tok[48] = {0};
  if (httpd_req_get_hdr_value_str(req, "X-OTA-Token", tok, sizeof(tok)) != ESP_OK || strcmp(tok, OTA_TOKEN) != 0) {
    httpd_resp_send_err(req, HTTPD_403_FORBIDDEN, "token");
    return ESP_FAIL;
  }
  if (req->content_len < 100000 || !Update.begin(req->content_len)) {   // a real image is >1 MB; Update checks it fits the slot
    httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "size");
    return ESP_FAIL;
  }
  rx_busy = true;                                        // no mic UDP while the image streams in
  static uint8_t chunk[1024];
  size_t total = 0;
  while (total < req->content_len) {
    size_t want = req->content_len - total;
    if (want > sizeof(chunk)) want = sizeof(chunk);
    int r = httpd_req_recv(req, (char*)chunk, want);
    if (r == HTTPD_SOCK_ERR_TIMEOUT) continue;
    if (r <= 0 || Update.write(chunk, r) != (size_t)r) {
      Update.abort();
      rx_busy = false;
      httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "write");
      return ESP_FAIL;
    }
    total += r;
  }
  if (!Update.end(true)) {                               // true = verify image header/hash before switching slots
    rx_busy = false;
    httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "verify");
    return ESP_FAIL;
  }
  httpd_resp_send(req, "OK rebooting", HTTPD_RESP_USE_STRLEN);
  ota_reboot = true;                                     // loop() restarts after the reply has left
  return ESP_OK;
#endif
}

static void start_http() {
  httpd_config_t cfg = HTTPD_DEFAULT_CONFIG();
  cfg.server_port = 80;
  cfg.recv_wait_timeout = 10;
  cfg.max_uri_handlers = 16;
  cfg.stack_size = 16384;   // default 4 KB overflowed in the clip handlers (stack canary panic)
  httpd_handle_t server = nullptr;
  if (httpd_start(&server, &cfg) != ESP_OK) { Serial.println("HTTP server FAILED"); return; }
  httpd_uri_t cap = { "/capture", HTTP_GET,  capture_handler, nullptr };
  httpd_uri_t ply = { "/play",    HTTP_POST, play_handler,    nullptr };
  httpd_uri_t sts = { "/status",  HTTP_GET,  status_handler,  nullptr };
  httpd_register_uri_handler(server, &cap);
  httpd_register_uri_handler(server, &ply);
  httpd_register_uri_handler(server, &sts);
  httpd_uri_t cpu = { "/clip",      HTTP_PUT,  clip_put_handler,   nullptr };
  httpd_uri_t cpl = { "/playclip",  HTTP_POST, clip_play_handler,  nullptr };
  httpd_uri_t cls = { "/clips",     HTTP_GET,  clips_handler,      nullptr };
  httpd_uri_t clr = { "/clipclear", HTTP_POST, clip_clear_handler, nullptr };
  httpd_uri_t vol = { "/volume",    HTTP_POST, volume_handler,     nullptr };
  httpd_uri_t upd = { "/update",    HTTP_POST, update_handler,     nullptr };
  httpd_register_uri_handler(server, &upd);
  httpd_register_uri_handler(server, &vol);
  httpd_uri_t pwr = { "/power",     HTTP_POST, power_handler,      nullptr };
  httpd_register_uri_handler(server, &pwr);
  httpd_uri_t mic = { "/mic",       HTTP_POST, mic_handler,        nullptr };
  httpd_register_uri_handler(server, &mic);
  httpd_register_uri_handler(server, &cpu);
  httpd_register_uri_handler(server, &cpl);
  httpd_register_uri_handler(server, &cls);
  httpd_register_uri_handler(server, &clr);
  httpd_uri_t reg = { "/reg",       HTTP_POST, reg_handler,        nullptr };
  httpd_register_uri_handler(server, &reg);
  httpd_uri_t lpp = { "/loopprobe", HTTP_POST, loopprobe_handler,  nullptr };
  httpd_uri_t lpd = { "/loopdump",  HTTP_GET,  loopdump_handler,   nullptr };
  httpd_register_uri_handler(server, &lpp);
  httpd_register_uri_handler(server, &lpd);
}

// ---------- Wi-Fi ----------
static int scan_n = 0;

static void scan_wifi() {
  WiFi.scanDelete();
  int n = scan_n = WiFi.scanNetworks();
  Serial.printf("WiFi scan: %d networks (2.4 GHz only)\n", n);
  for (int i = 0; i < n && i < 15; ++i)
    Serial.printf("  %-28s ch%-2d %4d dBm auth=%d\n", WiFi.SSID(i).c_str(), WiFi.channel(i), WiFi.RSSI(i), (int)WiFi.encryptionType(i));
}

// BSSID of `ssid` on `channel` from the last scan (nullptr = not seen)
static const uint8_t* find_bssid(const char* ssid, int channel) {
  for (int i = 0; i < scan_n; ++i)
    if (WiFi.SSID(i) == ssid && WiFi.channel(i) == channel) return WiFi.BSSID(i);
  return nullptr;
}

static void connect_wifi() {
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);   // modem sleep adds 100+ ms jitter to UDP audio
  scan_wifi();
  while (true) {
    for (const auto& w : WIFI_LIST) {
      if (w.channel) {
        const uint8_t* bssid = find_bssid(w.ssid, w.channel);
        if (!bssid) { Serial.printf("WiFi: %s on ch%d not seen\n", w.ssid, w.channel); continue; }
        Serial.printf("WiFi: trying %s (ch%d)", w.ssid, w.channel);
        WiFi.begin(w.ssid, w.pass, w.channel, bssid);
      } else {
        Serial.printf("WiFi: trying %s", w.ssid);
        WiFi.begin(w.ssid, w.pass);
      }
      for (int i = 0; i < 20 && WiFi.status() != WL_CONNECTED; ++i) { delay(500); Serial.print("."); }
      if (WiFi.status() == WL_CONNECTED) {
        Serial.printf("\nWiFi OK: %s  IP %s\n", w.ssid, WiFi.localIP().toString().c_str());
        return;
      }
      Serial.printf(" no (status %d)\n", (int)WiFi.status());
      WiFi.disconnect(true);
      delay(200);
    }
    scan_wifi();   // nothing joined: show what this Atom can actually see
  }
}

static void send_text(const IPAddress& ip, const char* s) {
  udp.beginPacket(ip, BRAIN_PORT);
  udp.write((const uint8_t*)s, strlen(s));
  udp.endPacket();
}

// ---------- IMU: motion events (imu_events.h) ----------
// The Atom's orientation inside each plush is unknown, so "upright" is learned per toy (2 s of stillness) and kept in NVS.
// With nothing saved the first still 2 s after boot is used provisionally (HELLO imu=1) until a parent presses Calibrate.
static imu::Detector detector;
static bool     imu_ok = false, imu_confirmed = false, imu_cal_request = false;
static bool     imu_sleeping = false, imu_soft = false;
static char     imu_pending[32] = {0};   // a clip waiting for the speaker to be free (the event's own yell, or the wake-up)
static uint32_t imu_pending_ms = 0;
static uint32_t imu_last_ms = 0, imu_next_snore = 0;
static uint8_t  imu_snores_left = 0;   // breaths before the sleeping toy goes quiet (random per sleep)

static void imu_save_cal(bool confirmed) {
  Preferences p;
  p.begin("imu", false);
  imu::Vec u = detector.upright();
  p.putFloat("ux", u.x); p.putFloat("uy", u.y); p.putFloat("uz", u.z);
  p.putBool("ok", confirmed);
  p.end();
}

static void imu_load_cal() {
  Preferences p;
  p.begin("imu", true);
  imu::Vec u{p.getFloat("ux", 0), p.getFloat("uy", 0), p.getFloat("uz", 0)};
  imu_confirmed = p.getBool("ok", false);
  p.end();
  if (u.len() > 0.5f) detector.setUpright(u);
}

// Plays /clips/<name> from flash on this toy, never over the brain's speech. Returns false if it could not start.
static bool local_clip(const char* name, bool soft) {
  if (eco || playing || play_pending || rx_busy.load() || !fs_ok) return false;
  local_claim.store(true);
  if (rx_busy.load()) { local_claim.store(false); return false; }   // an upload got there first
  size_t got = load_clip(name);
  if (!got) { local_claim.store(false); return false; }
  play_len = got; play_rate = SAMPLE_RATE; imu_soft = soft;
  std::atomic_thread_fence(std::memory_order_seq_cst);
  play_pending = true;                 // from here play_pending/playing guard the buffer
  local_claim.store(false);
  return true;
}

static int imu_state() { return !imu_ok ? 0 : (detector.calibrated() && imu_confirmed ? 2 : 1); }

static void imu_event(imu::Event e) {
  const char* n = imu::name(e);
  Serial.printf("IMU event: %s\n", n);
  char m[32];
  snprintf(m, sizeof(m), "IMU %s", n);
  if (brain_known) send_text(brain_ip, m);
  char clip[32];
  snprintf(clip, sizeof(clip), "imu_%s", n);
  switch (e) {
    case imu::SLEEP: imu_sleeping = true; imu_next_snore = millis(); imu_snores_left = 6 + esp_random() % 10; break;   // loop() plays the snore, softly, until upright
    case imu::WOKEN:
      imu_sleeping = false;
      strlcpy(imu_pending, "imu_woken", sizeof(imu_pending)); imu_pending_ms = millis();
      if (playing && imu_snoring) M5.Speaker.stop();   // the snore stops the moment the toy is upright (never the brain's speech)
      break;
    case imu::ROCKED:
      if (!local_clip(clip, true)) { strlcpy(imu_pending, clip, sizeof(imu_pending)); imu_pending_ms = millis(); }
      break;
    default:
      if (playing && imu_snoring) M5.Speaker.stop();   // a toss while asleep: the yell wins over the snore
      if (!local_clip(clip, false)) { strlcpy(imu_pending, clip, sizeof(imu_pending)); imu_pending_ms = millis(); }
      break;
  }
}

static void imu_poll() {
  if (!imu_ok) return;
  uint32_t now = millis();
  if (now - imu_last_ms < 20) return;   // 50 Hz
  imu_last_ms = now;
  float ax, ay, az, gx, gy, gz;
  if (!M5.Imu.getAccel(&ax, &ay, &az) || !M5.Imu.getGyro(&gx, &gy, &gz)) return;
  imu::Vec a{ax, ay, az}, g{gx, gy, gz};
  if (imu_cal_request || !detector.calibrated()) {
    if (detector.calibrate(now, a, g)) {
      bool parent = imu_cal_request;
      imu_confirmed = parent;
      imu_cal_request = false;
      imu_sleeping = false; imu_pending[0] = 0;   // the detector forgot its state: so does the toy
      imu_save_cal(parent);
      Serial.printf("IMU upright learned (%s)\n", parent ? "parent" : "provisional");
      if (brain_known) send_text(brain_ip, parent ? "IMU calibrated" : "IMU provisional");
    }
    return;
  }
  imu::Event e = detector.update(now, a, g);
  if (e != imu::NONE) imu_event(e);
}

static void service_udp() {
  uint32_t now = millis();
  if (now - last_hello > 3000) {
    last_hello = now;
    char h[224];
    snprintf(h, sizeof(h), "HELLO %s cam=%d mic=%d spk=%d fw=%s sfix=%u sfail=%u mfix=%u mfail=%u clips=%d vol=%u imu=%d duck=1",
             mac_str, cam_ok, M5.Mic.isEnabled(), M5.Speaker.isEnabled(), FW_VERSION,
             spk_fix, spk_fail, mic_fix, mic_fail, clip_count(), spk_volume, imu_state());
    // 3.8/3.9: broadcast only while looking for the brain. A broadcast every 3 s stalled this loop for ~270 ms on a busy WiFi,
    // and the mic ring overran (measured: gaps of 12-14 frames every 3.0 s in the mic stream).
    if (brain_known) send_text(brain_ip, h);
    else send_text(IPAddress(255, 255, 255, 255), h);
  }
  if (brain_known && now - last_ack > 15000) {
    brain_known = false;
    Serial.println("Brain lost — back to broadcast");
  }
  int n = udp.parsePacket();
  while (n > 0) {
    char buf[32] = {0};
    udp.read(buf, sizeof(buf) - 1);
    if (strncmp(buf, "SYNC ", 5) == 0) {
      char r[48];
      snprintf(r, sizeof(r), "SYNCR %s %lld", buf + 5, (long long)esp_timer_get_time());
      udp.beginPacket(udp.remoteIP(), udp.remotePort());   // reply to whoever asked (the brain's socket)
      udp.write((const uint8_t*)r, strlen(r));
      udp.endPacket();
    } else if (strncmp(buf, "CALIB", 5) == 0) {
      imu_cal_request = true;   // learn "upright" from the next 2 s of stillness (stand the toy up first)
      imu_sleeping = false;
    } else if (strncmp(buf, "STOP", 4) == 0) {
      M5.Speaker.stop();   // do_playback's wait loop then ends and the mic comes back
    } else if (strncmp(buf, "DUCK ", 5) == 0) {   // 3.12: DUCK <percent of the volume setting>: a suspected cut-in, not saved to NVS
      int p = atoi(buf + 5); if (p < 1 || p > 100) p = 50;
      if (playing) M5.Speaker.setVolume((uint8_t)(spk_volume * p / 100));
    } else if (strncmp(buf, "UNDUCK", 6) == 0) {
      M5.Speaker.setVolume(spk_volume);
    } else if (strncmp(buf, "ACK", 3) == 0) {
      if (!brain_known || brain_ip != udp.remoteIP())
        Serial.printf("HELLO ack from brain %s\n", udp.remoteIP().toString().c_str());
      brain_ip = udp.remoteIP();
      brain_known = true;
      last_ack = now;
    }
    n = udp.parsePacket();
  }
}

// ---------- audio ----------
static void mic_on()  { M5.Speaker.end(); M5.Mic.begin(); mic_gain_apply(); ensure_mic(); frames_rec = 0; chain_ok = false; }
static void spk_on()  { while (M5.Mic.isRecording()) M5.delay(1); M5.Mic.end(); M5.Speaker.begin(); ensure_speaker(); }

static void do_playback() {
  playing = true;
  play_pending = false;
  spk_on();
  if (imu_soft) M5.Speaker.setVolume((uint8_t)(spk_volume * 55 / 100));   // snore / lullaby hum: quiet
  imu_snoring = imu_soft && imu_sleeping;
  M5.Speaker.playRaw(play_buf, play_len, play_rate, false, 1, 0);
  char t[40];
  if (brain_known) {   // the brain turns this into a latency mark and places the clip on the listeners' timelines
    // 3.7: playRaw() only queues the clip; the speaker task copies it into the I2S DMA one buffer at a time, so the first
    // sample leaves about one DMA buffer later (dma_buf_len samples at the play rate). Estimate, not yet measured on hardware.
    int64_t first_us = esp_timer_get_time() + (int64_t)M5.Speaker.config().dma_buf_len * 1000000LL / (play_rate ? play_rate : SAMPLE_RATE);
    snprintf(t, sizeof(t), "PLAYING %lld", (long long)first_us);
    send_text(brain_ip, t);
  }
  while (M5.Speaker.isPlaying()) {
    M5.delay(1); service_udp(); imu_poll();
    if (imu_stop_req) { imu_stop_req = false; if (imu_snoring) M5.Speaker.stop(); }
  }
  imu_snoring = false;
  M5.Speaker.setVolume(spk_volume); imu_soft = false;   // 3.12: also undoes a DUCK left over from this line
  if (imu_sleeping) imu_next_snore = millis() + 1800;   // a breath between snores
  mic_on();
  playing = false;
  if (brain_known) {
    snprintf(t, sizeof(t), "PLAYED %lld", (long long)esp_timer_get_time());
    send_text(brain_ip, t);
  }
}


// ---------- 3.11-probe: duplex loopback ----------
static uint8_t reg_read(uint8_t addr, uint8_t reg) {
  m5gfx::i2c::i2c_temporary_switcher_t sw(1, GPIO_NUM_38, GPIO_NUM_39);
  auto v = m5gfx::i2c::readRegister8(1, addr, reg, 100000);
  sw.restore();
  return v.has_value() ? v.value() : 0xEE;
}

static void loop_probe_run() {
  playing = true;
  static const Reg DUPLEX_REGS[] = {{0x18,0x00,0x80},{0x18,0x01,0xBF},{0x18,0x02,0x18},{0x18,0x0D,0x01},{0x18,0x0E,0x02},
                                    {0x18,0x12,0x00},{0x18,0x13,0x10},{0x18,0x14,0x10},{0x18,0x17,0xFF},{0x18,0x1C,0x6A},
                                    {0x18,0x32,0xFF},{0x18,0x37,0x08},{0x18,0x44,0x58}};
  static const Reg ARM[] = {{0x18,0x0D,0x01}};
  Reg regs[NREGS(DUPLEX_REGS)];
  memcpy(regs, DUPLEX_REGS, sizeof(regs));
  regs[7].val = 0x10 | (mic_pga > 10 ? 10 : mic_pga);
  regs[8].val = mic_vol;
  regs[9].val = mic_hpf;
  size_t nf = (size_t)lp_secs * SAMPLE_RATE;
  free(lp_buf);
  lp_buf = (int16_t*)ps_calloc(nf * 3, 2);
  lp_frames = 0;
  i2s_chan_handle_t tx = nullptr, rx = nullptr;
  const char* stage = "alloc";
  int64_t t_first = 0; size_t n0 = 0, tx_done = 0, rx_done = 0, rx_short = 0;
  uint8_t r44 = 0xEE, r01 = 0xEE;
  if (lp_buf) {
    while (M5.Mic.isRecording()) M5.delay(1);
    M5.Mic.end(); M5.Speaker.end();
    stage = "channel";
    i2s_port_t port = (i2s_port_t)M5.Speaker.config().i2s_port;
    i2s_chan_config_t cc = I2S_CHANNEL_DEFAULT_CONFIG(port, I2S_ROLE_MASTER);
    cc.dma_desc_num = 6; cc.dma_frame_num = FRAME; cc.auto_clear = true;
    esp_err_t e = i2s_new_channel(&cc, &tx, &rx);
    if (e == ESP_OK) {
      stage = "init";
      i2s_std_config_t sc;
      memset(&sc, 0, sizeof(sc));
      sc.clk_cfg.clk_src = I2S_CLK_SRC_DEFAULT;
      sc.clk_cfg.sample_rate_hz = SAMPLE_RATE;
      sc.clk_cfg.mclk_multiple = I2S_MCLK_MULTIPLE_256;
      sc.slot_cfg.data_bit_width = I2S_DATA_BIT_WIDTH_16BIT;
      sc.slot_cfg.slot_bit_width = I2S_SLOT_BIT_WIDTH_16BIT;
      sc.slot_cfg.slot_mode = I2S_SLOT_MODE_STEREO;
      sc.slot_cfg.slot_mask = I2S_STD_SLOT_BOTH;
      sc.slot_cfg.ws_width = 16;
      sc.slot_cfg.ws_pol = false;
      sc.slot_cfg.bit_shift = true;
      sc.slot_cfg.left_align = true;
      sc.slot_cfg.big_endian = false;
      sc.slot_cfg.bit_order_lsb = false;
      sc.gpio_cfg.mclk = I2S_GPIO_UNUSED;
      sc.gpio_cfg.bclk = GPIO_NUM_8; sc.gpio_cfg.ws = GPIO_NUM_6;
      sc.gpio_cfg.dout = GPIO_NUM_5; sc.gpio_cfg.din = GPIO_NUM_7;
      e = i2s_channel_init_std_mode(tx, &sc);
      if (e == ESP_OK) e = i2s_channel_init_std_mode(rx, &sc);
      if (e == ESP_OK) { stage = "enable"; e = i2s_channel_enable(rx); }
      if (e == ESP_OK) e = i2s_channel_enable(tx);
      if (e == ESP_OK) {
        stage = "run";
        regs_write(regs, NREGS(regs));
        if (has_amp_expander) regs_write(AMP_WRITE, NREGS(AMP_WRITE));
        static int16_t rxb[FRAME * 2], txb[FRAME * 2];
        const float g = (lp_vol / 100.0f) * (lp_vol / 100.0f);
        size_t xi = 0;                                    // next clip sample to send
        uint32_t t0 = millis();
        while (rx_done < nf) {
          size_t got = 0, want = (nf - rx_done < FRAME ? nf - rx_done : FRAME);
          if (i2s_channel_read(rx, rxb, want * 4, &got, 200) != ESP_OK || got < want * 4) { ++rx_short; got = got / 4 * 4; }
          size_t gf = got / 4;
          for (size_t i = 0; i < gf; ++i) { lp_buf[(rx_done + i) * 3] = rxb[2 * i]; lp_buf[(rx_done + i) * 3 + 1] = rxb[2 * i + 1]; }
          if (millis() - t0 > 20 && millis() - t0 < 140 && ((millis() - t0) % 30) < 22) regs_write(ARM, 1);   // re-arm the capture path
          // start the clip once ~250 ms of silence are in; one chunk per read after that
          if (rx_done >= SAMPLE_RATE / 4 && (xi < play_len || tx_done < rx_done + 4 * FRAME)) {
            for (size_t i = 0; i < FRAME; ++i) {
              int32_t x = 0;
              if (xi + i < play_len) { x = (int32_t)(play_buf[xi + i] * g); x = x > 32767 ? 32767 : x < -32768 ? -32768 : x; }
              txb[2 * i] = txb[2 * i + 1] = (int16_t)x;
            }
            if (!t_first) { t_first = esp_timer_get_time(); n0 = rx_done; }
            size_t wr = 0;
            i2s_channel_write(tx, txb, sizeof(txb), &wr, 200);
            for (size_t i = 0; i < FRAME; ++i) {
              size_t at = n0 + (xi + i);
              if (at < nf) lp_buf[at * 3 + 2] = txb[2 * i];
            }
            xi += FRAME; tx_done += FRAME;
          }
          rx_done += gf;
          if (gf == 0) delay(2);
        }
        r44 = reg_read(0x18, 0x44); r01 = reg_read(0x18, 0x01);
        stage = "done";
      }
    }
    if (tx) { i2s_channel_disable(tx); i2s_del_channel(tx); }
    if (rx) { i2s_channel_disable(rx); i2s_del_channel(rx); }
    if (has_amp_expander) { static const Reg off[] = {{0x43,0x05,0x00}}; regs_write(off, 1); }
    lp_frames = nf;
  }
  mic_on();                                               // the toy is never left deaf
  { static const Reg loop_off[] = {{0x18,0x44,0x00}}; regs_write(loop_off, 1); }   // M5's 0x00=0x80 does not clear it
  uint8_t r44_after = reg_read(0x18, 0x44);
  snprintf(lp_info, sizeof(lp_info), "OK stage=%s frames=%u vol=%d n0=%u t_first_us=%lld rx_short=%u reg44_during=0x%02X reg01_during=0x%02X reg44_after=0x%02X clip_samples=%u",
           stage, (unsigned)nf, lp_vol, (unsigned)n0, (long long)t_first, (unsigned)rx_short, r44, r01, r44_after, (unsigned)play_len);
  Serial.println(lp_info);
  playing = false;
  lp_done = true;
}

static void stream_mic() {
  if (!M5.Mic.isEnabled()) { delay(5); return; }
  int16_t* slot = &mic_ring[ring_idx * FRAME * 2];
  // Capture time of this slot's first sample: it follows the previous slot back to back (the codec never stops), unless
  // we were late calling record(): then the codec had nothing to fill, audio was lost, and the slot starts when we asked.
  int64_t t_call = esp_timer_get_time();
  int64_t t_start = (chain_ok && chain_ts + FRAME_US > t_call) ? chain_ts + FRAME_US : t_call;
  if (!M5.Mic.record(slot, FRAME * 2, SAMPLE_RATE, true)) return;
  chain_ts = t_start;
  chain_ok = true;
  ring_ts[ring_idx] = t_start;
  // record() only returns once a queue slot frees, so the frame two
  // behind this one is complete.
  if (++frames_rec > 2 && brain_known && !rx_busy) {
    size_t done = (ring_idx + RING - 2) % RING;
    int64_t ts = ring_ts[done];
    // seq follows time: 1 per 20 ms, so lost audio is a gap (>=1 even if the stamps are a hair early)
    if (last_sent_ts) {
      int64_t gap = (ts - last_sent_ts + FRAME_US / 2) / FRAME_US;
      mic_seq += (uint16_t)(gap < 1 ? 1 : (gap > 0x7FFF ? 0x7FFF : gap));
    }
    last_sent_ts = ts;
    uint8_t pkt[3 + FRAME * 2 + 8];
    pkt[0] = 'M';
    pkt[1] = mic_seq & 0xFF;
    pkt[2] = mic_seq >> 8;
    const int16_t* st = &mic_ring[done * FRAME * 2];
    for (size_t i = 0; i < FRAME; ++i) {
      int32_t v = mic_ch == 0 ? st[2 * i] : mic_ch == 1 ? st[2 * i + 1] : (st[2 * i] + st[2 * i + 1] + 1) >> 1;
      v = mic_sh >= 0 ? v << mic_sh : v >> -mic_sh;
      int16_t o = v > 32767 ? 32767 : v < -32768 ? -32768 : (int16_t)v;
      memcpy(pkt + 3 + 2 * i, &o, 2);
    }
    memcpy(pkt + 3 + FRAME * 2, &ts, 8);           // little-endian int64 microseconds, same clock as SYNCR/PLAYING
    udp.beginPacket(brain_ip, BRAIN_PORT);
    udp.write(pkt, sizeof(pkt));
    udp.endPacket();
  }
  ring_idx = (ring_idx + 1) % RING;
}

// Proves the codec really answers (isEnabled() only reflects config) and the camera delivers frames.
static void boot_selftest() {
  if (play_buf && M5.Mic.isEnabled()) {
    for (int i = 0; i < 2; ++i) M5.Mic.record(play_buf, 8000, SAMPLE_RATE);   // 2nd half-second, after settle
    while (M5.Mic.isRecording()) M5.delay(1);
    double acc = 0; int peak = 0;
    for (int i = 0; i < 8000; ++i) { int v = play_buf[i]; acc += (double)v * v; peak = max(peak, abs(v)); }
    Serial.printf("Mic self-test: rms=%d peak=%d  (0/0 = codec not responding)\n", (int)sqrt(acc / 8000), peak);
  }
  spk_on();
  M5.Speaker.tone(880, 120);  M5.delay(160);
  M5.Speaker.tone(1320, 160); M5.delay(220);
  mic_on();
  Serial.println("Speaker self-test: two-note chirp played");
  if (cam_ok) {
    camera_fb_t* fb = esp_camera_fb_get();
    if (fb) { Serial.printf("Camera frame OK %ux%u (%u bytes)\n", fb->width, fb->height, fb->len); esp_camera_fb_return(fb); }
    else Serial.println("Camera frame FAILED");
  }
}

static void eco_set(bool on) {
  if (on == eco) return;
  if (on) {
    eco = true;                                          // play handlers refuse from here on
    while (playing || play_pending) { if (play_pending) do_playback(); else delay(5); }
    while (M5.Mic.isRecording()) M5.delay(1);
    M5.Mic.end(); M5.Speaker.end();
    if (cam_mu && xSemaphoreTake(cam_mu, pdMS_TO_TICKS(2000))) { cam_power_off(); xSemaphoreGive(cam_mu); }
    M5.Display.setBrightness(0);
    WiFi.setSleep(true);
    setCpuFrequencyMhz(80);
  } else {
    setCpuFrequencyMhz(240);
    WiFi.setSleep(false);
    M5.Display.setBrightness(128);
    mic_on();
    eco = false;
  }
  Serial.printf("Power saving %s\n", on ? "ON" : "off");
}

void setup() {
  Serial.begin(115200);
  delay(300);
  Serial.printf("\n=== %s boot ===\n", FW_VERSION);

  prefs.begin("toy", false);
  bool cam_first = prefs.getBool("camfirst", false);
#ifdef TOY_NO_CAMERA
  cam_first = true;   // diagnostic build: skip the camera entirely
  auto init_camera_on = [](int) { return false; };
#endif

  // Fallback path: camera before M5.begin() (set automatically after a failed boot).
  if (cam_first) {
    Serial.println("Camera-first boot order");
    cam_ok = init_camera_on(0) || init_camera_on(1);
  }

  auto cfg = M5.config();
  cfg.external_speaker.atomic_echo = true;   // Voice/Echo Base ES8311 — without this mic+speaker stay off
  M5.begin(cfg);
  Serial.printf("Board id %d\n", (int)M5.getBoard());
  {
    // The ES8311 puts its ADC data in the I2S slot M5Unified's mono mode doesn't
    // read (mono = all zeros). Capture stereo; record(..., mono) mixes it down.
    auto mc = M5.Mic.config();
    mc.stereo = true;
    mc.magnification = 2;   // with over_sampling 1 this is gain 1: the codec's own samples
    M5.Mic.config(mc);
  }
  {
    Preferences vp;
    vp.begin("toy", true);
    spk_volume = vp.getUChar("vol", 200);
    mic_pga = vp.getUChar("mpga", mic_pga);
    mic_vol = vp.getUChar("mvol", mic_vol);
    mic_hpf = vp.getUChar("mhpf", mic_hpf);
    mic_ch  = vp.getUChar("mch", mic_ch);
    mic_sh  = vp.getChar("msh", mic_sh);
    vp.end();
  }
  M5.Speaker.setVolume(spk_volume);
  Serial.printf("Speaker volume %u/255%s\n", spk_volume, spk_volume ? "" : " (muted)");
  imu_ok = M5.Imu.isEnabled();
  if (imu_ok) imu_load_cal();
  Serial.printf("IMU: %s, upright %s\n", imu_ok ? "enabled" : "NOT FOUND", imu_state() == 2 ? "calibrated" : (imu_state() == 1 ? "provisional" : "n/a"));

  if (!cam_first) {
    cam_ok = init_camera_on(0) || init_camera_on(1);
    if (!cam_ok) {
      Serial.println("Camera failed in both ports — rebooting with camera-first order");
      prefs.putBool("camfirst", true);
      delay(200);
      ESP.restart();
    }
  } else if (!cam_ok) {
    // Both orders failed: run audio-only, try normal order next boot.
    prefs.putBool("camfirst", false);
    Serial.println("Camera unavailable — running audio-only (toy has 'eyes closed')");
  }
  prefs.end();

  {  // newer Voice/Echo Base revision has a PI4IOE amp-enable expander at 0x43
    m5gfx::i2c::i2c_temporary_switcher_t sw(1, GPIO_NUM_38, GPIO_NUM_39);
    has_amp_expander = m5gfx::i2c::readRegister8(1, 0x43, 0x03, 100000).has_value();
    sw.restore();
  }
  fs_ok = LittleFS.begin(true, "/littlefs", 10, "spiffs");   // formats on first use
  if (fs_ok && !LittleFS.exists("/clips")) LittleFS.mkdir("/clips");
  Serial.printf("Amp expander: %s | clip storage: %s, %d clips, %u/%u bytes used\n",
                has_amp_expander ? "yes" : "no", fs_ok ? "OK" : "FAILED", clip_count(),
                fs_ok ? (unsigned)LittleFS.usedBytes() : 0, fs_ok ? (unsigned)LittleFS.totalBytes() : 0);

  mic_ring = (int16_t*)heap_caps_calloc(RING * FRAME * 2, sizeof(int16_t), MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
  play_buf = (int16_t*)heap_caps_malloc(PLAY_MAX * sizeof(int16_t), MALLOC_CAP_SPIRAM);
  if (!mic_ring || !play_buf) Serial.println("ALLOC FAILED (is PSRAM = OPI PSRAM?)");

  mic_on();
  Serial.println(M5.Mic.isEnabled()     ? "Mic enabled"     : "Mic DISABLED");
  Serial.println(M5.Speaker.isEnabled() ? "Speaker enabled" : "Speaker DISABLED");
  boot_selftest();
  cam_mu = xSemaphoreCreateMutex();
  cam_powered = cam_ok;
  xSemaphoreTake(cam_mu, portMAX_DELAY);
  cam_power_off();                     // camera (and the power LED) off until the first /capture
  xSemaphoreGive(cam_mu);
  Serial.printf("Codec repairs at boot: speaker %u (failed %u), mic %u (failed %u)\n", spk_fix, spk_fail, mic_fix, mic_fail);

  uint8_t m[6];
  esp_read_mac(m, ESP_MAC_WIFI_STA);   // eFuse MAC; WiFi.macAddress() is junk before Wi-Fi starts
  snprintf(mac_str, sizeof(mac_str), "%02X:%02X:%02X:%02X:%02X:%02X", m[0], m[1], m[2], m[3], m[4], m[5]);
  Serial.printf("MAC %s\n", mac_str);

  connect_wifi();
  udp.begin(ATOM_PORT);
  start_http();
  Serial.printf("=== READY  http://%s/capture  /status ===\n", WiFi.localIP().toString().c_str());
}

void loop() {
  M5.update();
  if (WiFi.status() != WL_CONNECTED) { Serial.println("WiFi dropped"); connect_wifi(); }
  service_udp();
  imu_poll();
  if (imu_pending[0] && !playing && !play_pending && !rx_busy.load()) {
    char c[32];
    strlcpy(c, imu_pending, sizeof(c));
    imu_pending[0] = 0;
    if (millis() - imu_pending_ms < 4000) local_clip(c, false);   // a yell that is seconds late is worse than none
  } else if (imu_sleeping && imu_snores_left && !playing && !play_pending && !rx_busy.load() && millis() >= imu_next_snore) {
    if (local_clip("imu_sleep", true)) imu_snores_left--; else imu_next_snore = millis() + 2000;
  }

  if (ota_reboot) { delay(500); ESP.restart(); }
  if (eco_req >= 0) { int r = eco_req; eco_req = -1; eco_set(r == 1); if (brain_known) send_text(brain_ip, r ? "POWER save" : "POWER on"); }
  if (eco) {                                             // no mic, no playback: the loop only keeps WiFi, UDP and the button
    if (M5.BtnA.wasClicked()) eco_req = 0;
    delay(20);
    return;
  }
  if (lp_req) { lp_req = false; loop_probe_run(); }
  if (play_pending) do_playback();
  stream_mic();
  cam_idle_check();

  if (M5.BtnA.wasHold() && brain_known)    send_text(brain_ip, "BTN hold");
  if (M5.BtnA.wasClicked() && brain_known) send_text(brain_ip, "BTN click");
  if (M5.BtnA.wasClicked() && !brain_known && !playing && !play_pending) {   // no brain: say hello from flash
    size_t got = load_clip("hello");
    if (got) { play_len = got; play_rate = SAMPLE_RATE; play_pending = true; }
  }
}
