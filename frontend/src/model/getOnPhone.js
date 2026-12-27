import { ref } from 'vue'

// "Dannify on your phone": a QR code a computer shows, that a phone's camera
// opens as the page with the newest APK (docs/android, on the project's
// GitHub Pages). The picture is drawn once by packaging/brand/make_qr.py.
export const PHONE_PAGE = 'https://riskraptor.github.io/Dannify/android/'

export const phoneDialogOpen = ref(false)

export function openGetOnPhone() {
  phoneDialogOpen.value = true
}
