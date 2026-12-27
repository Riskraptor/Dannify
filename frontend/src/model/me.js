import { ref, computed } from 'vue'
import API from '/src/model/api'

// Your Dannify profile: a name and a picture of your own, kept by the app on
// this device (Backend/dannify/profile.py). It is there signed out, and the
// same whichever Google account is signed in: the app's "you" shows it first
// (model/account.js displayName, displayPhoto), the Google account's only
// when it is empty. Changed in components/profile/ProfileEditor.vue, through
// model/profileEdit.js, which comes with it.

const me = ref({ name: '', picture: false, version: 0 })
const loaded = ref(false)
// The editor (a sheet on a phone, a dialog on a computer), mounted once in
// App.vue and fetched the first time it is opened.
export const profileEditorOpen = ref(false)

export function openProfileEditor() {
  profileEditorOpen.value = true
}

/** The profile as the server gave it back: kept, and shown everywhere. */
export function keepProfile(data) {
  if (data && typeof data === 'object') {
    me.value = { name: String(data.name || ''), picture: !!data.picture, version: Number(data.version) || 0 }
  }
  return me.value
}

async function load() {
  try {
    const res = await API.getProfile()
    keepProfile(res.data)
    loaded.value = true
  } catch {
    // Asked again the next time it is wanted.
  }
  return me.value
}

const pictureUrl = computed(() => (me.value.picture ? API.profilePictureURL(me.value.version) : ''))
const name = computed(() => me.value.name)

load()

export function useMe() {
  return { me, loaded, name, pictureUrl, load }
}
