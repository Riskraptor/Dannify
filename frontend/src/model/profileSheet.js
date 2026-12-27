import { ref } from 'vue'

// A phone's "you": the places not needed every day, one tap behind your
// picture at the top of each of the bottom bar's places, in a panel from the
// left (components/phone/PhoneDrawer.vue), as Spotify has it. On a computer
// they are in the sidebar and the account menu.

export const profileOpen = ref(false)

export function openProfileSheet() {
  profileOpen.value = true
}
