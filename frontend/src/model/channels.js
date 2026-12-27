import API from '/src/model/api'
import { useAccount } from '/src/model/account'
import { stopIfOff } from '/src/model/control'
import { toast } from '/src/model/toast'
import { t } from '/src/i18n'

// Which of the Google account's channels Dannify acts as. One sign-in can
// own more than one (brand accounts), and someone's music can be on the
// second one (Backend/dannify/account.py, "Channels"). Picked in Settings
// (components/settings/SettingsAccount.vue), which is the only place that
// loads this; the account's own channel is the default.

/** The account's channels, `[]` when they cannot be listed (nothing to pick). */
export async function loadChannels() {
  const account = useAccount()
  if (!account.signedIn.value) return []
  try {
    const res = await API.getChannels()
    account.channel.value = (res.data && res.data.current) || ''
    return (res.data && res.data.channels) || []
  } catch {
    return []
  }
}

/** Do everything as channel *id* ('' for the account's own). */
export async function switchChannel(id) {
  const account = useAccount()
  if (stopIfOff('account')) return false
  account.busy.value = true
  try {
    await API.setChannel(id || '')
  } catch {
    toast(t('profile.channelFailed'), { tone: 'error' })
    return false
  } finally {
    account.busy.value = false
  }
  await account.reload()
  window.dispatchEvent(new CustomEvent('dannify:account-changed'))
  toast(t('profile.channelSwitched', { name: account.profile.value.name || '' }), {
    tone: 'success',
    icon: 'ph:user-circle',
  })
  return true
}
