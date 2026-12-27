import { ref } from 'vue'

import API from '/src/model/api'

// The query the title-bar search box and the Search view share. Dannify is
// search-first: there is no "paste a link" mode any more, so this is just
// the live term plus the legacy /api/songs/search helper a few callers use.

const searchTerm = ref('')
// The field has the focus: what is in it is newer than anything the address says.
const fieldFocused = ref(false)
const results = ref()
const isSearching = ref(false)
const error = ref(false)
const errorValue = ref('')
// Only the newest question's answer counts: answers can arrive in any order.
let turn = 0

/**
 * Whether coming to the field selects its words, ready to be typed over. As in
 * a browser's address bar, on a computer; not on a touch screen, and not when
 * it is only the window that came back (another program, a phone's keyboard
 * coming up): that is the middle of a word. Selected regardless, the first
 * letter typed went under the second, and on a phone the first word did
 * ("Sauti Sol Melanin" became "Sol Melanin").
 */
export function selectsOnFocus(words, { touch = false, windowCameBack = false } = {}) {
  return !!words && !touch && !windowCameBack
}

/**
 * What the field holds once the address says *query*: that, unless somebody is
 * typing in it. The page can take a moment to come after the address, and what
 * was typed in that moment went.
 */
export function termForAddress(term, query, fieldFocused) {
  return !fieldFocused && (term || '').trim() !== query ? query : term
}

function useSearchManager() {
  function searchFor(query) {
    const mine = ++turn
    results.value = []
    isSearching.value = true
    searchTerm.value = query
    error.value = false
    errorValue.value = ''
    API.search(query)
      .then((res) => {
        if (mine !== turn) return
        if (res.status === 200) {
          results.value = res.data
        } else {
          error.value = true
          errorValue.value = res.toString()
        }
      })
      .catch((err) => {
        if (mine !== turn) return
        error.value = true
        errorValue.value = err.message
      })
      .finally(() => {
        if (mine === turn) isSearching.value = false
      })
  }

  return {
    searchTerm,
    fieldFocused,
    isSearching,
    results,
    error,
    errorValue,
    searchFor,
  }
}

export { useSearchManager }
