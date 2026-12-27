import { words, type Lang } from '../i18n';
import { HOST } from './release';

/** What Downloader on a TV is told to open: it redirects to the newest APK. */
export const tvUrl = `${HOST}/apk`;

/** The words the download picker island needs, and nothing more. */
export function pickerWords(lang: Lang) {
  const w = words(lang);
  return {
    ...w.dl,
    names: { windows: w.platforms.windows, macos: w.platforms.macos, linux: w.platforms.linux, android: w.platforms.android, tv: w.platforms.tv },
    windowsSub: w.platforms.windowsSub, macosSub: w.platforms.macosSub, linuxSub: w.platforms.linuxSub,
    androidSub: w.platforms.androidSub, tvSub: w.platforms.tvSub, appleSilicon: w.platforms.appleSilicon, intel: w.platforms.intel,
    thisDevice: w.common.thisDevice, downloadFor: w.common.downloadFor, versionSize: w.common.versionSize, tvUrl,
  };
}
