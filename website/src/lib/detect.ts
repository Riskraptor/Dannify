// Which device and processor the page is opened on, as far as the browser
// says. User-Agent Client Hints first (Chromium: the only way to tell an
// Arm Windows PC or a Mac's processor, and an Android phone's), then the
// User-Agent and navigator.platform. `sure` is false when it is a guess.

export type Device = {
  os: '' | 'windows' | 'macos' | 'linux' | 'android' | 'tv' | 'ios' | 'chromeos';
  arch: '' | 'arm64' | 'arm32' | 'x86_64' | 'x86';
  sure: boolean;
};

type Hints = { architecture?: string; bitness?: string; platform?: string };

function osFromUa(ua: string): Device['os'] {
  if (/Android/i.test(ua)) return /AFT|BRAVIA|GoogleTV|Android TV|SmartTV|\bTV\b/i.test(ua) ? 'tv' : 'android';
  if (/iPhone|iPad|iPod/i.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1)) return 'ios';
  if (/CrOS/.test(ua)) return 'chromeos';
  if (/Macintosh|Mac OS X/.test(ua)) return 'macos';
  if (/Windows/.test(ua)) return 'windows';
  if (/Linux|X11/.test(ua)) return 'linux';
  return '';
}

function archFromText(text: string): Device['arch'] {
  if (/aarch64|arm64|armv8/i.test(text)) return 'arm64';
  if (/armv7|armv6|armeabi|\barm\b/i.test(text)) return 'arm32';
  if (/x86_64|x86-64|amd64|x64|win64|wow64/i.test(text)) return 'x86_64';
  if (/i[3-6]86|\bx86\b/i.test(text)) return 'x86';
  return '';
}

function macGpu(): Device['arch'] {
  try {
    const gl = document.createElement('canvas').getContext('webgl');
    const dbg = gl && gl.getExtension('WEBGL_debug_renderer_info');
    const gpu = dbg ? String(gl!.getParameter(dbg.UNMASKED_RENDERER_WEBGL)) : '';
    if (/Apple/i.test(gpu)) return 'arm64';
    if (/Intel|AMD|Radeon|NVIDIA/i.test(gpu)) return 'x86_64';
  } catch {
    /* no answer */
  }
  return '';
}

export async function detect(): Promise<Device> {
  const ua = navigator.userAgent || '';
  const platform = navigator.platform || '';
  let os = osFromUa(ua);
  let arch: Device['arch'] = '';
  let sure = false;

  const uad = (navigator as Navigator & { userAgentData?: { getHighEntropyValues?: (h: string[]) => Promise<Hints> } }).userAgentData;
  if (uad && uad.getHighEntropyValues) {
    try {
      const v = await uad.getHighEntropyValues(['architecture', 'bitness', 'platform']);
      if (v.architecture === 'arm') arch = v.bitness === '32' ? 'arm32' : 'arm64';
      else if (v.architecture === 'x86') arch = v.bitness === '32' ? 'x86' : 'x86_64';
      sure = Boolean(arch);
    } catch {
      /* hints refused */
    }
  }
  if (!arch) {
    // Android browsers keep the processor out of the User-Agent, but most
    // still name it in navigator.platform ("Linux aarch64", "Linux armv8l").
    arch = archFromText(`${ua} ${platform}`);
    if (os === 'macos' && !arch) arch = macGpu();
    sure = false;
  }
  if (os === 'macos' && arch === 'x86') arch = 'x86_64';
  return { os, arch, sure };
}

/** The Android file for this device: arm64 unless it is plainly Intel or AMD. */
export function apkArch(d: Device): 'arm64' | 'x86_64' {
  return d.arch === 'x86_64' || d.arch === 'x86' ? 'x86_64' : 'arm64';
}
