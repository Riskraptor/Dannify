<template>
  <Teleport to="body">
    <transition name="rp-modal">
      <!-- Listening together: start a room or join one, then everything
           about it in one place. A page on a phone, a window on a computer. -->
      <div v-if="open" class="rp-backdrop" :class="{ 'is-phone': phone }" @mousedown.self="close">
        <div ref="shell" class="rp-shell" :class="{ 'is-inside': inside }" role="dialog" aria-modal="true" aria-labelledby="rp-title" tabindex="-1">
          <header class="rp-head">
            <button v-if="phone" class="rp-back press" :aria-label="t('common.close')" @click="close">
              <Icon icon="ph:arrow-left-bold" class="h-[22px] w-[22px]" />
            </button>
            <h2 id="rp-title" class="rp-title">{{ t('rooms.title') }}</h2>
            <span v-if="room.status === 'in'" class="rp-live"><span class="rp-live-dot" />{{ t('rooms.live') }}</span>
            <RoomRole v-if="myStanding" :kind="myStanding" class="rp-head-role" />
            <button v-if="!phone" class="icon-btn is-round press" :title="t('common.close')" :aria-label="t('common.close')" @click="close">
              <Icon icon="ph:x-bold" class="h-4 w-4" />
            </button>
          </header>

          <!-- The connection went: the room is kept a while, and this device
               goes back in by itself. -->
          <div v-if="room.status === 'lost'" class="rp-lost" role="status">
            <span class="spinner h-4 w-4 shrink-0" aria-hidden="true" />
            <span class="min-w-0 flex-1">
              <span class="block font-semibold">{{ t('rooms.lost') }}</span>
              <span class="rp-lost-sub block">{{ placeLeft > 0 ? t('rooms.placeKept', { time: mmss(placeLeft) }) : t('rooms.stillTrying') }}</span>
            </span>
          </div>

          <div class="rp-body" :class="{ 'is-chat': inside && pane === 'chat' }">
            <!-- Not in a room. -->
            <template v-if="room.status === 'idle'">
              <div class="rp-hero">
                <div class="rp-faces" aria-hidden="true">
                  <span class="rp-face is-a"><Icon icon="ph:headphones-fill" class="h-6 w-6" /></span>
                  <span class="rp-face is-b"><Icon icon="ph:music-notes-fill" class="h-7 w-7" /></span>
                  <span class="rp-face is-c"><Icon icon="ph:headphones-fill" class="h-6 w-6" /></span>
                </div>
                <p class="rp-lead">{{ t('rooms.lead') }}</p>
              </div>

              <!-- Who they are there: needed, offered from the device's own
                   name, and kept once changed. -->
              <label class="rp-field">
                <span class="rp-label">{{ t('rooms.nameLabel') }}</span>
                <span class="rp-name-row" :class="{ 'is-missing': nameMissing }">
                  <span class="rp-avatar" :style="tint(name)" aria-hidden="true">{{ initial(name) }}</span>
                  <input
                    ref="nameEl"
                    v-model="name"
                    class="rp-name-input"
                    type="text"
                    maxlength="32"
                    autocomplete="nickname"
                    dir="auto"
                    required
                    :placeholder="t('rooms.listener')"
                    @input="nameMissing = false"
                  />
                </span>
                <span class="rp-name-hint" :class="{ 'is-bad': nameMissing }">{{ nameMissing ? t('rooms.nameNeeded') : t('rooms.nameHint') }}</span>
              </label>

              <p v-if="room.error && !codeError" class="rp-error" role="alert">
                <Icon icon="ph:warning-circle-fill" class="h-4 w-4 shrink-0" />{{ t(room.error, room.errorParams || undefined) }}
              </p>

              <button class="btn-accent btn-pill press rp-big" :disabled="busy" @click="startRoom">
                <Icon icon="ph:broadcast-bold" class="h-5 w-5" />
                {{ t('rooms.start') }}
              </button>

              <div class="rp-or"><span>{{ t('rooms.or') }}</span></div>

              <!-- Six boxes for the six characters: each pressed for itself,
                   filled as they are typed, and all at once from a pasted
                   code or invite. -->
              <div class="rp-join">
                <RoomCodeBoxes ref="boxes" v-model="code" :error="codeError" @complete="onComplete" @invite="onInvite" />
                <div class="rp-join-acts">
                  <button class="btn btn-pill press" type="button" @click="pasteInvite">
                    <Icon icon="ph:clipboard-text" class="h-4 w-4" />{{ t('rooms.pasteInvite') }}
                  </button>
                  <button ref="joinEl" class="btn-accent btn-pill press rp-join-go" type="button" :disabled="code.length !== 6 || busy" @click="joinRoom">
                    {{ t('rooms.join') }}
                    <Icon icon="ph:arrow-right-bold" class="h-4 w-4 rp-flip" />
                  </button>
                </div>
              </div>
            </template>

            <!-- On its way in. -->
            <div v-else-if="room.status === 'waking' || room.status === 'connecting' || room.status === 'waiting'" class="rp-wait">
              <span class="rp-orbit" aria-hidden="true"><Icon :icon="room.status === 'waiting' ? 'ph:hand-waving' : 'ph:broadcast-bold'" class="h-7 w-7" /></span>
              <p class="rp-wait-title" role="status">
                {{ room.status === 'waking' ? t('rooms.waking') : room.status === 'waiting' ? t('rooms.waitingHost') : t('rooms.connecting') }}
              </p>
              <p v-if="room.status === 'waking'" class="rp-wait-hint">{{ t('rooms.wakingHint') }}</p>
              <p v-else-if="room.status === 'waiting'" class="rp-wait-hint">{{ t('rooms.waitingHint') }}</p>
              <button class="btn btn-pill press" @click="cancel">{{ t('common.cancel') }}</button>
            </div>

            <!-- In a room: the room, what is said in it, who is in it. -->
            <template v-else>
              <nav class="rp-tabs" role="tablist" :aria-label="t('rooms.title')">
                <button
                  v-for="tab in TABS"
                  :id="`rp-tab-${tab}`"
                  :key="tab"
                  class="rp-tab press"
                  role="tab"
                  :aria-selected="pane === tab ? 'true' : 'false'"
                  :aria-controls="`rp-pane-${tab}`"
                  :tabindex="pane === tab ? 0 : -1"
                  :class="{ 'is-on': pane === tab }"
                  @click="pane = tab"
                  @keydown="onTabKey"
                >
                  {{ tab === 'room' ? t('rooms.tabRoom') : tab === 'chat' ? t('rooms.tabChat') : t('rooms.tabPeople') }}
                  <span v-if="tab === 'chat' && privateUnread" class="rp-badge is-mention" :aria-label="t('rooms.privateNewCount', { count: privateUnread })"
                    ><Icon icon="ph:lock-simple-fill" class="inline h-3 w-3" aria-hidden="true" /> {{ privateUnread > 99 ? '99+' : privateUnread }}</span
                  >
                  <span v-if="tab === 'chat' && room.unread" class="rp-badge" :class="{ 'is-mention': room.mentions }" :aria-label="t('rooms.newMessages', { count: room.unread })"
                    ><template v-if="room.mentions">@ </template>{{ room.unread > 99 ? '99+' : room.unread }}</span
                  >
                  <span v-else-if="tab === 'room' && room.role === 'host' && room.knocks.length" class="rp-badge" :aria-label="t('rooms.knocks')">{{ room.knocks.length }}</span>
                  <span v-else-if="tab === 'people'" class="rp-count">{{ listening }}</span>
                </button>
              </nav>

              <section
                v-if="pane === 'room'"
                id="rp-pane-room"
                class="rp-pane"
                :class="{ 'has-company': !alone && room.now }"
                role="tabpanel"
                aria-labelledby="rp-tab-room"
              >
                <p v-if="idleLeft" class="rp-idle" role="status">
                  <Icon icon="ph:hourglass-medium" class="h-4 w-4 shrink-0" />
                  <span>{{ t('rooms.idleBanner', { when: idleLeft }) }}</span>
                </p>
                <section class="rp-code-card">
                  <p class="rp-label">{{ t('rooms.codeLabel') }}</p>
                  <p class="rp-code" dir="ltr" :aria-label="room.code.split('').join(' ')">
                    <span>{{ room.code.slice(0, 3) }}</span><span>{{ room.code.slice(3) }}</span>
                  </p>
                  <!-- A TV shows the code for the room to read; it has nothing to paste
                       into or share with. -->
                  <div v-if="!isTv && allowed('invite')" class="rp-code-acts">
                    <button class="btn btn-pill press" @click="copy">
                      <Icon :icon="copied === 'code' ? 'ph:check-bold' : 'ph:copy'" class="h-4 w-4" />{{ copied === 'code' ? t('rooms.copiedShort') : t('rooms.copy') }}
                    </button>
                    <button class="btn-accent btn-pill press" @click="share">
                      <Icon :icon="copied === 'invite' ? 'ph:check-bold' : 'ph:share-network'" class="h-4 w-4" />{{ copied === 'invite' ? t('rooms.copiedShort') : t('rooms.share') }}
                    </button>
                  </div>
                  <p v-if="room.role === 'host' && codeLife === 'ended'" class="rp-life is-ended">
                    <Icon icon="ph:clock-countdown" class="h-4 w-4 shrink-0" />{{ t('rooms.codeEndedHost') }}
                  </p>
                  <p v-else-if="room.role === 'host' && codeLife" class="rp-life" :class="{ 'is-soon': codeSoon }">
                    <Icon icon="ph:clock" class="h-4 w-4 shrink-0" />{{ t('rooms.codeLife', { time: codeLife }) }}
                  </p>
                  <p v-else-if="!isTv && allowed('invite')" class="rp-invite-hint">{{ t('rooms.inviteWorks') }}</p>
                  <p v-else-if="!isTv" class="rp-invite-hint">{{ t('rooms.inviteNotAllowed') }}</p>
                  <button
                    v-if="room.role === 'host' && can('renew')"
                    class="rp-renew press"
                    :class="{ 'is-strong': codeLife === 'ended' || codeSoon }"
                    @click="renewCode"
                  >
                    <Icon icon="ph:arrows-clockwise-bold" class="h-4 w-4" />{{ t('rooms.renew') }}
                  </button>
                </section>

                <p v-if="room.role === 'host' && alone && room.status === 'in'" class="rp-note">
                  <Icon icon="ph:user-circle-plus" class="h-5 w-5 shrink-0" />{{ t('rooms.alone') }}
                </p>
                <p v-if="room.role === 'guest' && hostAway" class="rp-note is-warn">
                  <Icon icon="ph:wifi-slash" class="h-5 w-5 shrink-0" /><span class="min-w-0">{{ t('rooms.hostAway', { name: isolate(hostName) }) }}</span>
                </p>

                <div v-if="room.status !== 'lost' && room.role !== 'host'" class="rp-status" :class="`is-${statusTone}`">
                  <span class="rp-status-dot" />
                  <span class="min-w-0 flex-1" dir="auto">{{ statusText }}</span>
                  <button v-if="room.role === 'guest' && !room.following" class="rp-chip-btn press" @click="eng.catchUp()">{{ t('rooms.catchUp') }}</button>
                </div>

                <!-- What the room plays, and what comes after it. -->
                <section v-if="room.now" class="rp-now" :class="{ 'is-playing': room.now.playing }">
                  <!-- The cover, large, over a glow of its own colours. -->
                  <div class="rp-now-glow" aria-hidden="true">
                    <CoverImage :src="room.now.track.cover" radius="none" class="h-full w-full" />
                  </div>
                  <div class="rp-now-song">
                    <CoverImage :src="room.now.track.cover" radius="lg" class="rp-now-art shrink-0" />
                    <span class="min-w-0 flex-1">
                      <span class="rp-now-eyebrow">
                        <span v-if="room.now.playing" class="rp-eq" aria-hidden="true"><i /><i /><i /></span>
                        {{ room.now.playing ? t('rooms.nowPlaying') : t('rooms.nowPaused') }}
                        <span v-if="room.role === 'guest' && room.following && room.sync === 'synced'" class="rp-now-sync">
                          <Icon icon="ph:check-circle-fill" class="h-3.5 w-3.5" />{{ t('rooms.inStep') }}
                        </span>
                      </span>
                      <span class="rp-now-title block truncate" dir="auto">{{ room.now.track.title }}</span>
                      <span class="rp-row-sub block truncate" dir="auto">{{ room.now.track.artist }}</span>
                      <span v-if="nowLength" class="rp-now-time">
                        <span class="rp-now-bar" role="progressbar" :aria-valuenow="Math.round(nowAt)" aria-valuemin="0" :aria-valuemax="Math.round(nowLength)">
                          <i :style="{ width: `${Math.min(100, (nowAt / nowLength) * 100)}%` }" />
                        </span>
                        <span class="rp-now-clock">{{ mmss(nowAt) }} / {{ mmss(nowLength) }}</span>
                      </span>
                      <span v-if="listeners.length" class="rp-now-faces" :aria-label="t('rooms.listeningCount', { count: listeners.length })">
                        <span v-for="m in listeners.slice(0, 5)" :key="m.id" class="rp-now-face" :style="tint(m.name)" :title="m.name">{{ initial(m.name) }}</span>
                        <span v-if="listeners.length > 5" class="rp-now-face is-more">+{{ listeners.length - 5 }}</span>
                      </span>
                    </span>
                  </div>
                  <template v-if="room.now.queue.length">
                    <p class="rp-label">{{ t('rooms.upNext') }}</p>
                    <div v-for="(q, i) in room.now.queue" :key="`${i}-${q.id || q.title}`" class="rp-next">
                      <span class="rp-next-n">{{ i + 1 }}</span>
                      <CoverImage :src="q.cover" radius="sm" class="h-9 w-9 shrink-0" />
                      <span class="min-w-0 flex-1">
                        <span class="rp-row-name block truncate" dir="auto">{{ q.title }}</span>
                        <span class="rp-row-sub block truncate" dir="auto">{{ q.artist }}</span>
                      </span>
                    </div>
                  </template>
                </section>

                <div class="rp-react" role="group" :aria-label="t('rooms.react')">
                  <button v-for="e in EMOJI" :key="e" class="rp-emoji press" :aria-label="e" :disabled="room.status !== 'in'" @click="eng.react(e)">{{ e }}</button>
                </div>

                <!-- At the door (host). -->
                <section v-if="room.role === 'host' && room.knocks.length" class="rp-section">
                  <h3 class="rp-h">{{ t('rooms.knocks') }}</h3>
                  <div v-for="k in room.knocks" :key="k.id" class="rp-row">
                    <span class="rp-avatar" :style="tint(k.name)">{{ initial(k.name) }}</span>
                    <span class="rp-row-name min-w-0 flex-1 truncate"><bdi>{{ k.name }}</bdi></span>
                    <button class="btn btn-pill press rp-small" @click="eng.letIn(k.id, false)">{{ t('rooms.deny') }}</button>
                    <button class="btn-accent btn-pill press rp-small" @click="eng.letIn(k.id, true)">{{ t('rooms.letIn') }}</button>
                  </div>
                </section>

                <!-- Suggestions (host). -->
                <section v-if="room.role === 'host' && room.suggestions.length" class="rp-section">
                  <h3 class="rp-h">{{ t('rooms.suggestions') }}</h3>
                  <div v-for="s in room.suggestions" :key="s.id" class="rp-row">
                    <CoverImage :src="s.track.cover" radius="sm" class="h-10 w-10 shrink-0" />
                    <span class="min-w-0 flex-1">
                      <span class="rp-row-name block truncate" dir="auto">{{ s.track.title }}</span>
                      <span class="rp-row-sub block truncate">{{ t('rooms.from', { name: isolate(s.from.name) }) }}</span>
                    </span>
                    <button class="icon-btn is-round press" :title="t('rooms.dismiss')" :aria-label="t('rooms.dismiss')" @click="eng.dismissSuggestion(s.id)">
                      <Icon icon="ph:x-bold" class="h-4 w-4" />
                    </button>
                    <button class="btn-accent btn-pill press rp-small" @click="eng.acceptSuggestion(s.id)">
                      <Icon icon="ph:queue-bold" class="h-4 w-4" />{{ t('rooms.playNext') }}
                    </button>
                  </div>
                </section>

                <label v-if="room.role === 'host'" class="rp-switch">
                  <span class="min-w-0 flex-1">
                    <span class="block font-semibold">{{ t('rooms.askFirst') }}</span>
                    <span class="rp-row-sub block">{{ t('rooms.askFirstText') }}</span>
                  </span>
                  <input type="checkbox" class="switch" :checked="room.ask" @change="eng.setAsk($event.target.checked)" />
                </label>
                <label v-if="room.role === 'host' && room.canChat" class="rp-switch">
                  <span class="min-w-0 flex-1">
                    <span class="block font-semibold">{{ t('rooms.chatSwitch') }}</span>
                    <span class="rp-row-sub block">{{ t('rooms.chatKept') }}</span>
                  </span>
                  <input type="checkbox" class="switch" :checked="room.chatOn" @change="eng.setChat($event.target.checked)" />
                </label>
                <label class="rp-switch">
                  <span class="min-w-0 flex-1">
                    <span class="block font-semibold">{{ t('rooms.sounds') }}</span>
                    <span class="rp-row-sub block">{{ t('rooms.soundsText') }}</span>
                  </span>
                  <input type="checkbox" class="switch" :checked="soundsOn" @change="toggleSounds($event.target.checked)" />
                </label>
                <div v-if="askNotify" class="rp-switch">
                  <span class="min-w-0 flex-1">
                    <span class="block font-semibold">{{ t('rooms.notifyTitle') }}</span>
                    <span class="rp-row-sub block">{{ t('rooms.notifyText') }}</span>
                  </span>
                  <button class="btn btn-pill press rp-small" @click="allowNotify">{{ t('rooms.notifyAllow') }}</button>
                </div>
                <p v-if="room.role !== 'host'" class="rp-hint"><Icon icon="ph:lightbulb" class="h-4 w-4 shrink-0" />{{ t('rooms.guestHint') }}</p>

                <div class="rp-foot">
                  <button class="btn btn-pill press" @click="eng.leave()">
                    <Icon icon="ph:sign-out" class="h-4 w-4 rp-flip" />{{ t('rooms.leave') }}
                  </button>
                  <button v-if="room.role === 'host'" class="btn btn-pill press rp-danger" @click="endRoom">
                    <Icon icon="ph:stop-circle" class="h-4 w-4" />{{ t('rooms.end') }}
                  </button>
                </div>
              </section>

              <div v-else-if="pane === 'chat'" id="rp-pane-chat" class="rp-chat" role="tabpanel" aria-labelledby="rp-tab-chat">
                <!-- The room's chat and each private conversation, one at a
                     time; shown once there is a private one to go to. -->
                <nav v-if="convos.length && !(phone && room.privateOpen)" class="rp-convos" :aria-label="t('rooms.conversations')">
                  <button class="rp-convo press" :class="{ 'is-on': !room.privateOpen }" :aria-current="!room.privateOpen ? 'true' : undefined" @click="room.privateOpen = ''">
                    <Icon icon="ph:users-three" class="h-4 w-4 shrink-0" aria-hidden="true" />{{ t('rooms.roomChat') }}
                    <span v-if="room.unread && room.privateOpen" class="rp-badge" :aria-label="t('rooms.newMessages', { count: room.unread })">{{ room.unread > 99 ? '99+' : room.unread }}</span>
                  </button>
                  <button
                    v-for="c in convos"
                    :key="c.id"
                    class="rp-convo is-private press"
                    :class="{ 'is-on': room.privateOpen === c.id, 'is-gone': c.gone }"
                    :aria-current="room.privateOpen === c.id ? 'true' : undefined"
                    :aria-label="t('rooms.privateWith', { name: c.name })"
                    @click="room.privateOpen = c.id"
                  >
                    <Icon icon="ph:lock-simple-fill" class="h-3.5 w-3.5 shrink-0" aria-hidden="true" /><bdi class="min-w-0 truncate">{{ c.name }}</bdi>
                    <span v-if="c.unread" class="rp-badge is-mention" :aria-label="t('rooms.privateNewCount', { count: c.unread })">{{ c.unread > 99 ? '99+' : c.unread }}</span>
                  </button>
                </nav>
                <RoomPrivate v-if="room.privateOpen && room.privates[room.privateOpen]" :key="room.privateOpen" ref="privateRef" />
                <RoomChat v-else ref="chatRef" />
              </div>

              <section v-else id="rp-pane-people" class="rp-pane" role="tabpanel" aria-labelledby="rp-tab-people">
                <form class="rp-field" @submit.prevent="renameMe">
                  <span class="rp-label">{{ t('rooms.yourName') }}</span>
                  <span class="rp-name-row">
                    <span class="rp-avatar" :style="tint(myName)" aria-hidden="true">{{ initial(myName) }}</span>
                    <input v-model="myName" class="rp-name-input" type="text" maxlength="32" autocomplete="nickname" dir="auto" required :aria-label="t('rooms.yourName')" />
                    <button class="btn btn-pill press rp-small" type="submit" :disabled="!myName.trim() || myName.trim() === ((room.you && room.you.name) || '')">
                      {{ t('rooms.rename') }}
                    </button>
                  </span>
                </form>
                <section class="rp-section">
                  <h3 class="rp-h">{{ t('rooms.people', { count: listening }) }}</h3>
                  <div
                    v-for="m in people"
                    :key="m.id"
                    class="rp-row"
                    :class="{ 'is-away': m.away, 'is-press': phone && room.you && m.id !== room.you.id }"
                    @click="phone && room.you && m.id !== room.you.id && personSheet(m, $event)"
                  >
                    <span class="rp-avatar room-ring" :class="`is-${typingIds.has(m.id) ? 'typing' : m.away ? 'away' : roleOf(m.id) || 'member'}`" :style="tint(m.name)">
                      {{ initial(m.name) }}
                      <span v-if="typingIds.has(m.id)" class="rp-avatar-typing" :title="t('rooms.typingOne', { name: m.name })"><i /><i /><i /></span>
                    </span>
                    <span class="min-w-0 flex-1">
                      <span class="rp-row-name block truncate"><bdi>{{ m.name }}</bdi><template v-if="room.you && m.id === room.you.id"> ({{ t('rooms.you') }})</template></span>
                      <span class="rp-row-roles">
                        <RoomRole :kind="roleOf(m.id) || 'member'" small />
                        <RoomRole v-if="m.away" kind="away" small />
                        <RoomRole v-if="typingIds.has(m.id)" kind="typing" small />
                      </span>
                    </span>
                    <!-- On a phone a row is too narrow for all this: pressed, it
                         opens a sheet of the same things, in words. -->
                    <template v-if="phone && room.you && m.id !== room.you.id">
                      <span v-if="room.privates[m.id] && room.privates[m.id].unread" class="rp-badge is-mention" :aria-label="t('rooms.privateNewCount', { count: room.privates[m.id].unread })"
                        ><Icon icon="ph:lock-simple-fill" class="inline h-3 w-3" aria-hidden="true" /> {{ room.privates[m.id].unread }}</span
                      >
                      <button class="icon-btn is-round press" :title="t('rooms.personOptions', { name: m.name })" :aria-label="t('rooms.personOptions', { name: m.name })" @click.stop="personSheet(m, $event)">
                        <Icon icon="ph:dots-three-vertical-bold" class="h-[18px] w-[18px]" />
                      </button>
                    </template>
                    <template v-else-if="!phone">
                    <button
                      v-if="can('private') && room.you && m.id !== room.you.id"
                      class="icon-btn is-round press rp-private-btn"
                      :class="{ 'is-off': privateRefusal(m.id) }"
                      :title="privateRefusal(m.id) ? t(privateRefusal(m.id), { name: m.name }) : t('rooms.privateStart', { name: m.name })"
                      :aria-label="privateRefusal(m.id) ? t(privateRefusal(m.id), { name: m.name }) : t('rooms.privateStart', { name: m.name })"
                      :disabled="!!privateRefusal(m.id)"
                      @click="chatPrivately(m)"
                    >
                      <Icon icon="ph:lock-simple" class="h-4 w-4" />
                      <span v-if="room.privates[m.id] && room.privates[m.id].unread" class="rp-badge is-mention rp-private-count">{{ room.privates[m.id].unread }}</span>
                    </button>
                    <button
                      v-if="room.canChat && room.you && m.id !== room.you.id && (room.chatOn || room.role === 'host') && allowed('chat')"
                      class="icon-btn is-round press"
                      :title="t('rooms.mentionThem', { name: m.name })"
                      :aria-label="t('rooms.mentionThem', { name: m.name })"
                      @click="mentionThem(m)"
                    >
                      <Icon icon="ph:at" class="h-4 w-4" />
                    </button>
                    <template v-if="room.role === 'host' && room.you && m.id !== room.you.id">
                      <button
                        v-if="can('roles')"
                        class="icon-btn is-round press"
                        :class="{ 'is-on': m.role === 'co' }"
                        :title="m.role === 'co' ? t('rooms.unmakeCo') : t('rooms.makeCo')"
                        :aria-label="m.role === 'co' ? t('rooms.unmakeCo') : t('rooms.makeCo')"
                        :aria-pressed="m.role === 'co'"
                        @click="eng.setRole(m.id, m.role === 'co' ? 'member' : 'co')"
                      >
                        <Icon :icon="m.role === 'co' ? 'ph:shield-star-fill' : 'ph:shield-star'" class="h-4 w-4" />
                      </button>
                      <button class="icon-btn is-round press" :title="t('rooms.makeHost')" :aria-label="t('rooms.makeHost')" @click="eng.makeHost(m.id)">
                        <Icon icon="ph:crown-simple" class="h-4 w-4" />
                      </button>
                      <button class="icon-btn is-round press" :title="t('rooms.remove')" :aria-label="t('rooms.remove')" @click="removeThem(m)">
                        <Icon icon="ph:user-minus" class="h-4 w-4" />
                      </button>
                    </template>
                    </template>
                  </div>
                </section>
                <section v-if="can('roles')" class="rp-section">
                  <h3 class="rp-h">{{ t('rooms.permsTitle') }}</h3>
                  <div v-for="perm in PERMS" :key="perm.key" class="rp-perm">
                    <span class="rp-perm-name">
                      <Icon :icon="perm.icon" class="h-4 w-4 shrink-0" />
                      {{ t(perm.label) }}
                    </span>
                    <button v-if="room.role === 'host' && phone" class="rp-perm-pick press" type="button" :aria-label="`${t(perm.label)}: ${t(levelLabel(room.perms[perm.key]))}`" @click="levelSheet(perm, $event)">
                      {{ t(levelLabel(room.perms[perm.key])) }}
                      <Icon icon="ph:caret-right-bold" class="h-3.5 w-3.5 rp-flip" aria-hidden="true" />
                    </button>
                    <span v-else-if="room.role === 'host'" class="rp-seg" role="radiogroup" :aria-label="t(perm.label)">
                      <button
                        v-for="level in LEVELS"
                        :key="level.key"
                        class="rp-seg-btn press"
                        :class="{ 'is-on': (room.perms[perm.key] || 'everyone') === level.key }"
                        role="radio"
                        :aria-checked="(room.perms[perm.key] || 'everyone') === level.key"
                        @click="eng.setPerms({ [perm.key]: level.key })"
                      >
                        {{ t(level.label) }}
                      </button>
                    </span>
                    <span v-else class="rp-perm-level">{{ t(levelLabel(room.perms[perm.key])) }}</span>
                  </div>
                </section>
              </section>
            </template>
          </div>
        </div>
      </div>
    </transition>
  </Teleport>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Icon } from '@iconify/vue'
import CoverImage from '../ui/CoverImage.vue'
import RoomCodeBoxes from './RoomCodeBoxes.vue'
import RoomChat from './RoomChat.vue'
import RoomPrivate from './RoomPrivate.vue'
import RoomRole from './RoomRole.vue'
import { useI18n, currentLocale } from '/src/i18n'
import { useUi } from '/src/model/ui'
import { room, hostName, listening, inviteLink, can, allowed, roleOf, privateRefusal, privateUnread } from '/src/model/room/state'
import { findCode } from '/src/model/room/code'
import * as eng from '/src/model/room/engine'
import { initial, isolate, left, mmss, tint } from '/src/model/room/chat'
import { soundsOn, setSounds, play } from '/src/model/sounds'
import { canAskWeb, askWeb } from '/src/model/notify'
import { copyText } from '/src/model/clipboard'
import { shareText, isAndroid, isTv } from '/src/desktop/bridge'
import { confirmDialog } from '/src/model/dialog'
import { openContextMenu } from '/src/model/contextMenu'
import { toast } from '/src/model/toast'

const props = defineProps({
  open: { type: Boolean, default: false },
  // A room's code from an invite link, to join with. (Not always a string:
  // App.vue passes on whatever the opener handed it.)
  invite: { type: [String, Object], default: '' },
})
const emit = defineEmits(['close'])
const { t } = useI18n()
const ui = useUi()
const phone = computed(() => ui.isCompact.value)
const EMOJI = ['🔥', '❤️', '👏', '😂', '😮', '🎉', '💃', '🎶']
const TABS = ['room', 'chat', 'people']
// What the admin decides members may do (a relay from 5.0), and the levels.
const PERMS = [
  { key: 'control', label: 'rooms.permControl', icon: 'ph:play-pause' },
  { key: 'queue', label: 'rooms.permQueue', icon: 'ph:queue' },
  { key: 'chat', label: 'rooms.permChat', icon: 'ph:chat-circle-dots' },
  { key: 'media', label: 'rooms.permMedia', icon: 'ph:image' },
  { key: 'invite', label: 'rooms.permInvite', icon: 'ph:user-plus' },
]
const LEVELS = [
  { key: 'everyone', label: 'rooms.levelEveryone' },
  { key: 'co', label: 'rooms.levelCo' },
  { key: 'admin', label: 'rooms.levelAdmin' },
]
function levelLabel(level) {
  return (LEVELS.find((l) => l.key === level) || LEVELS[0]).label
}
// What the relay said about a code, shown under the boxes.
const CODE_ERRORS = ['rooms.noRoom', 'rooms.oldCode', 'rooms.codeEnded', 'rooms.roomFull', 'rooms.slowDown', 'rooms.slowDownFor', 'rooms.denied', 'rooms.doorWaited']

const name = ref(eng.defaultName())
const nameMissing = ref(false)
const nameEl = ref(null)
const code = ref('')
const boxes = ref(null)
const joinEl = ref(null)
const busy = computed(() => room.status !== 'idle')
const inside = computed(() => room.status === 'in' || room.status === 'lost')
const pane = ref('room')
const chatRef = ref(null)
const myName = ref('')
const copied = ref('')
const askNotify = ref(canAskWeb())
// An invite pasted that has ended: not joined by itself.
let endedCode = ''

const codeError = computed(() => (CODE_ERRORS.includes(room.error) ? t(room.error, room.errorParams || undefined) : ''))
const alone = computed(() => listening.value <= 1)
const hostAway = computed(() => {
  const host = room.members.find((m) => m.host)
  return !!(host && host.away)
})
const people = computed(() => {
  // The host first, then you, then the rest as they came.
  const me = room.you && room.you.id
  return [...room.members].sort((a, b) => (b.host - a.host) || ((b.id === me) - (a.id === me)))
})
const typingIds = computed(() => new Set(room.typing.map((x) => x.id)))
// What this device is in the room, for its header: reconnecting says so.
const myStanding = computed(() => {
  if (room.status === 'lost') return 'reconnecting'
  return room.status === 'in' && room.you ? roleOf(room.you.id) || 'member' : ''
})
// The private conversations, the latest first.
const convos = computed(() => {
  const last = (c) => (c.messages.length ? c.messages[c.messages.length - 1].local : 0)
  return Object.values(room.privates).sort((a, b) => last(b) - last(a))
})
const privateRef = ref(null)
function chatPrivately(m) {
  if (!eng.startPrivate(m)) return
  pane.value = 'chat'
}
// A phone's sheet of what can be done about someone. What cannot be done now
// says why, in the place it would have been.
function personSheet(m, e) {
  const host = room.role === 'host'
  const refusal = can('private') ? privateRefusal(m.id) : ''
  const standing = t({ admin: 'rooms.roleAdmin', co: 'rooms.roleCo' }[roleOf(m.id)] || 'rooms.roleMember')
  openContextMenu(e, [
    { sheetHead: { title: m.name, sub: standing } },
    can('private') && { label: refusal ? t(refusal, { name: m.name }) : t('rooms.privateStart', { name: m.name }), icon: 'ph:lock-simple', disabled: !!refusal, action: () => chatPrivately(m) },
    room.canChat && (room.chatOn || host) && allowed('chat') && { label: t('rooms.mentionThem', { name: m.name }), icon: 'ph:at', action: () => mentionThem(m) },
    host && can('roles') && { label: t(m.role === 'co' ? 'rooms.unmakeCo' : 'rooms.makeCo'), icon: 'ph:shield-star', action: () => eng.setRole(m.id, m.role === 'co' ? 'member' : 'co') },
    host && { label: t('rooms.makeHost'), icon: 'ph:crown-simple', action: () => eng.makeHost(m.id) },
    host && { divider: true },
    host && { label: t('rooms.remove'), icon: 'ph:user-minus', danger: true, action: () => removeThem(m) },
  ])
}
function levelSheet(perm, e) {
  const now = room.perms[perm.key] || 'everyone'
  openContextMenu(e, [
    { sheetHead: { title: t(perm.label) } },
    ...LEVELS.map((level) => ({ label: t(level.label), checked: now === level.key, action: () => eng.setPerms({ [perm.key]: level.key }) })),
  ])
}

// A clock for what counts down: the place kept while the connection is
// gone (each second), the code's life (each half minute).
const now = ref(Date.now())
let ticker = 0
watch(
  () => [props.open, room.status],
  () => {
    clearInterval(ticker)
    if (!props.open || !inside.value) return
    now.value = Date.now()
    ticker = setInterval(() => (now.value = Date.now()), room.status === 'lost' ? 1000 : 30_000)
  },
  { immediate: true }
)
// Where the room's song is, a second at a time while the room's window
// shows it: from the last state the admin's device said (pos at its time).
const nowTick = ref(Date.now())
let nowTimer = 0
watch(
  () => [props.open, pane.value, room.now && room.now.playing],
  ([open, shown, playing]) => {
    clearInterval(nowTimer)
    nowTick.value = Date.now()
    if (open && shown === 'room' && playing) nowTimer = setInterval(() => (nowTick.value = Date.now()), 1000)
  },
  { immediate: true }
)
onBeforeUnmount(() => clearInterval(nowTimer))
const nowLength = computed(() => (room.now && Number(room.now.track.duration)) || 0)
const nowAt = computed(() => {
  const n = room.now
  if (!n || !Number.isFinite(n.pos)) return 0
  const since = n.playing && n.local ? Math.max(0, (nowTick.value - n.local) / 1000) * (n.rate || 1) : 0
  return Math.min(nowLength.value || Infinity, n.pos + since)
})
const listeners = computed(() => room.members.filter((m) => !m.away))
const placeLeft = computed(() => (room.lostAt ? Math.max(0, Math.round((room.grace || 90) - (now.value - room.lostAt) / 1000)) : 0))
const codeLife = computed(() => {
  if (!room.codeEnds || !can('expiry')) return ''
  if (room.codeEnds <= now.value) return 'ended'
  return left(room.codeEnds, now.value, currentLocale.value)
})
// Music paused too long: when the session ends, counted down.
const idleLeft = computed(() => {
  if (!room.idle || room.idle.stage !== 'remind' || !room.idle.ends || room.idle.ends <= now.value) return ''
  return left(room.idle.ends, now.value, currentLocale.value)
})
const codeSoon = computed(() => !!room.codeEnds && room.codeEnds - now.value < 60 * 60 * 1000 && room.codeEnds > now.value)

// What the chat shows is read: no count, no bubbles over the app.
watch(
  () => props.open,
  (on) => eng.seePanel(on),
  { immediate: true }
)
watch(
  () => props.open && pane.value === 'chat' && inside.value && !room.privateOpen && room.chatAtEnd,
  (on) => eng.seeChat(on),
  { immediate: true }
)
watch(
  () => (props.open && pane.value === 'chat' && inside.value ? room.privateOpen : ''),
  (id) => eng.seePrivate(id),
  { immediate: true }
)
watch(
  () => room.you && room.you.name,
  (now) => {
    myName.value = now || ''
  },
  { immediate: true }
)
// Out of the room: next time it opens on the room, not on the chat.
watch(
  () => room.status,
  async (now, was) => {
    if (now === 'idle') {
      pane.value = 'room'
      // Back at the door with what the relay said about the code: the boxes,
      // ready to put it right.
      if (was && was !== 'idle' && codeError.value) {
        await nextTick()
        boxes.value?.focus()
      }
    }
  }
)
// A different code: what was said of the last one no longer holds.
watch(code, () => {
  if (CODE_ERRORS.includes(room.error)) {
    room.error = ''
    room.errorParams = null
  }
})
// An invite link: its code in the boxes, and Join ready to press. Only a
// code: anything else handed over (a button's click, once) is no invite.
// Already in a room: the one it is for says so, another asks before leaving
// (an invite opened in a room did nothing at all, without a word).
async function takeInvite(got) {
  const found = typeof got === 'string' ? findCode(got) : null
  if (!found) return
  if (room.status === 'idle') {
    code.value = found.code
    await nextTick()
    joinEl.value?.focus({ preventScroll: true })
    return
  }
  if (found.code === room.code) {
    toast(t('rooms.alreadyIn'), { icon: 'ph:users-three', key: 'room-invite' })
    return
  }
  const yes = await confirmDialog({
    title: t('rooms.switchTitle'),
    message: t('rooms.switchText', { code: found.code }),
    confirmText: t('rooms.switchJoin'),
    icon: 'ph:users-three',
  })
  if (!yes || room.status === 'idle') return
  const who = (room.you && room.you.name) || name.value.trim() || eng.defaultName()
  eng.leave()
  name.value = who
  code.value = found.code
  eng.join(found.code, who)
}
// The invite this window opened with; after that every invite opened, the same
// one again too (App.vue keeps the last code, so a second press of the same
// link changed nothing it could watch).
function onOpenRoom(e) {
  const given = e && e.detail && e.detail.code
  if (typeof given === 'string' && given) takeInvite(given)
}
onMounted(() => {
  window.addEventListener('dannify:open-room', onOpenRoom)
  takeInvite(props.invite)
})

function renameMe() {
  if (!myName.value.trim()) return
  eng.rename(myName.value)
  toast(t('rooms.renamed'), { icon: 'ph:check-circle', tone: 'success' })
}

const shell = ref(null)

// Escape, and a phone's back: closed, as any window of the app (what is
// open in the chat closes first).
function onKey(e) {
  if (e.key !== 'Escape' || document.querySelector('.cm-layer') || document.querySelector('.dlg-layer, [role="alertdialog"]')) return
  e.preventDefault()
  e.stopPropagation()
  if (privateRef.value && privateRef.value.closePopover()) return
  if (chatRef.value && chatRef.value.closePopover()) return
  close()
}
watch(
  () => props.open,
  async (on) => {
    window.removeEventListener('keydown', onKey, true)
    if (!on) return
    window.addEventListener('keydown', onKey, true)
    askNotify.value = canAskWeb()
    if (room.openTab) {
      if (inside.value) pane.value = room.openTab
      room.openTab = ''
    }
    if (room.status === 'idle' && !name.value) {
      const offered = await eng.suggestedName()
      if (!name.value) name.value = offered
    }
    await nextTick()
    if (!props.invite) shell.value?.focus({ preventScroll: true })
  },
  { immediate: true }
)
// Asked for the chat while already open (a bubble, a notification).
watch(
  () => room.openTab,
  (tab) => {
    if (!tab || !props.open) return
    if (inside.value) pane.value = tab
    room.openTab = ''
  }
)
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKey, true)
  window.removeEventListener('dannify:open-room', onOpenRoom)
  clearInterval(ticker)
})

// Arrow keys move between the tabs, as tabs do.
function onTabKey(e) {
  if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight' && e.key !== 'Home' && e.key !== 'End') return
  e.preventDefault()
  const i = TABS.indexOf(pane.value)
  const rtl = getComputedStyle(e.currentTarget).direction === 'rtl'
  const step = (e.key === 'ArrowRight') !== rtl ? 1 : -1
  const next = e.key === 'Home' ? 0 : e.key === 'End' ? TABS.length - 1 : (i + step + TABS.length) % TABS.length
  pane.value = TABS[next]
  nextTick(() => document.getElementById(`rp-tab-${TABS[next]}`)?.focus())
}

const statusTone = computed(() => {
  if (room.role === 'host') return 'good'
  return { synced: 'good', catching: 'warn', loading: 'warn', paused: 'muted', waiting: 'muted', missing: 'bad' }[room.sync] || 'muted'
})
const statusText = computed(() => {
  if (room.role === 'host') return t('rooms.youHost')
  const who = hostName.value
  return {
    synced: t('rooms.inSync', { name: who }),
    catching: t('rooms.catching'),
    loading: t('rooms.loading'),
    paused: t('rooms.pausedForYou'),
    waiting: t('rooms.nothingPlaying', { name: who }),
    missing: t('rooms.songUnavailable'),
  }[room.sync]
})

function close() {
  emit('close')
}
// A name is needed to be in a room: asked for, not made up.
function named() {
  if (name.value.trim()) {
    eng.keepName(name.value)
    return true
  }
  nameMissing.value = true
  nameEl.value?.focus()
  return false
}
function startRoom() {
  if (named()) eng.start(name.value)
}
function joinRoom() {
  if (code.value.length === 6 && !busy.value && named()) eng.join(code.value, name.value)
}
// Six there: in at once, unless the invite it came from has ended (then it
// is said, and Join is there to try anyway).
function onComplete(full) {
  if (busy.value) return
  if (full === endedCode) {
    endedCode = ''
    nextTick(() => joinEl.value?.focus({ preventScroll: true }))
    return
  }
  if (name.value.trim()) joinRoom()
  else {
    nameMissing.value = true
    nameEl.value?.focus()
  }
}
function onInvite(found) {
  if (found.ends && found.ends < Date.now()) {
    endedCode = found.code
    boxes.value?.tell(t('rooms.inviteEnded'))
  }
}
async function pasteInvite() {
  await boxes.value?.paste()
}
function cancel() {
  eng.leave()
}
async function endRoom() {
  const yes = await confirmDialog({
    title: t('rooms.endTitle'),
    message: t('rooms.endText'),
    confirmText: t('rooms.end'),
    danger: true,
    icon: 'ph:stop-circle',
  })
  if (yes) eng.end()
}
async function renewCode() {
  const yes = await confirmDialog({
    title: t('rooms.renewTitle'),
    message: t('rooms.renewText'),
    confirmText: t('rooms.renew'),
    icon: 'ph:arrows-clockwise',
  })
  if (yes) eng.renew()
}
async function removeThem(m) {
  const yes = await confirmDialog({
    title: t('rooms.removeTitle', { name: m.name }),
    message: t('rooms.removeText'),
    confirmText: t('rooms.remove'),
    danger: true,
    icon: 'ph:user-minus',
  })
  if (yes) eng.removeMember(m.id)
}
function mentionThem(m) {
  pane.value = 'chat'
  room.privateOpen = ''
  nextTick(() => chatRef.value?.mention(m))
}
function invite() {
  return t('rooms.shareText', { code: room.code, link: inviteLink(room.code, can('expiry') ? room.codeEnds : 0) })
}
let copiedTimer = 0
function showCopied(what) {
  copied.value = what
  clearTimeout(copiedTimer)
  copiedTimer = setTimeout(() => (copied.value = ''), 2200)
}
async function copy() {
  if (await copyText(room.code)) showCopied('code')
}
async function share() {
  if (isAndroid && (await shareText(invite()))) return
  if (navigator.share) {
    try {
      await navigator.share({ text: invite() })
      return
    } catch (err) {
      // Put away: nothing more to do. Not allowed here: copied instead.
      if (err && err.name === 'AbortError') return
    }
  }
  if (await copyText(invite())) showCopied('invite')
}
function toggleSounds(on) {
  setSounds(on)
  if (on) play('message')
}
async function allowNotify() {
  await askWeb()
  askNotify.value = canAskWeb()
}
</script>

<style scoped>
.rp-backdrop {
  position: fixed;
  inset: 0;
  z-index: 990;
  display: grid;
  place-items: center;
  padding: 16px;
  background: rgb(0 0 0 / 0.55);
  backdrop-filter: blur(10px) saturate(0.9);
}
[data-mode='light'] .rp-backdrop {
  background: rgb(210 214 222 / 0.7);
}
.rp-shell {
  display: flex;
  flex-direction: column;
  width: min(520px, 100%);
  max-height: min(820px, 100%);
  overflow: hidden;
  border-radius: 18px;
  border: 1px solid rgb(var(--c-tint) / 0.1);
  background: rgb(var(--c-elev));
  color: rgb(var(--c-fg));
  box-shadow: var(--shadow-pop);
  outline: none;
}
/* In a room: one height for every tab, so the chat has its room and the
   window does not jump between them. */
.rp-shell.is-inside {
  height: min(780px, 100%);
}
.rp-backdrop.is-phone {
  padding: 0;
  background: rgb(var(--c-panel));
  backdrop-filter: none;
}
.is-phone .rp-shell {
  width: 100%;
  height: 100%;
  max-height: none;
  border: 0;
  border-radius: 0;
  background: rgb(var(--c-panel));
  box-shadow: none;
  padding-top: var(--inset-top, 0px);
  padding-bottom: var(--inset-bottom, 0px);
}
.rp-head {
  display: flex;
  flex-shrink: 0;
  align-items: center;
  gap: 10px;
  padding: 16px 14px 8px 22px;
}
.is-phone .rp-head {
  height: 56px;
  padding: 0 14px 0 6px;
}
.rp-back {
  display: grid;
  place-items: center;
  width: 48px;
  height: 48px;
  border-radius: 999px;
}
.rp-title {
  flex: 1;
  font-size: 19px;
  font-weight: 800;
  letter-spacing: -0.015em;
}
.rp-live {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 10px;
  border-radius: 999px;
  background: rgb(var(--c-accent) / 0.15);
  color: rgb(var(--c-accent));
  font-size: 11px;
  font-weight: 800;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}
.rp-live-dot,
.rp-status-dot {
  width: 7px;
  height: 7px;
  flex-shrink: 0;
  border-radius: 50%;
  background: currentColor;
  animation: rp-pulse 1.6s ease-in-out infinite;
}
@keyframes rp-pulse {
  50% {
    opacity: 0.3;
  }
}
.rp-lost {
  display: flex;
  flex-shrink: 0;
  align-items: center;
  gap: 12px;
  margin: 0 22px 6px;
  padding: 10px 14px;
  border-radius: 14px;
  background: rgb(var(--c-warn) / 0.14);
  color: rgb(var(--c-warn));
  font-size: 13.5px;
}
.is-phone .rp-lost {
  margin: 0 16px 6px;
}
.rp-lost-sub {
  color: rgb(var(--c-fg) / 0.7);
  font-size: 12.5px;
  font-variant-numeric: tabular-nums;
}
.rp-body {
  display: flex;
  min-height: 0;
  flex: 1;
  flex-direction: column;
  gap: 14px;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 8px 22px 22px;
}
.is-phone .rp-body {
  padding: 8px 16px 20px;
}
.rp-body.is-chat {
  overflow: hidden;
  padding-bottom: 14px;
}
.rp-chat {
  display: flex;
  min-height: 0;
  flex: 1;
  flex-direction: column;
  gap: 8px;
}
.rp-convos {
  display: flex;
  flex-shrink: 0;
  gap: 6px;
  overflow-x: auto;
  padding: 2px;
  scrollbar-width: none;
}
.rp-convo {
  display: inline-flex;
  flex-shrink: 0;
  align-items: center;
  gap: 5px;
  max-width: 190px;
  padding: 5px 11px;
  border: 1px solid rgb(var(--c-tint) / 0.16);
  border-radius: 999px;
  color: rgb(var(--c-fg) / 0.75);
  font-size: 12.5px;
  font-weight: 700;
}
.rp-convo.is-on {
  border-color: rgb(var(--c-fg));
  background: rgb(var(--c-tint) / 0.1);
  color: rgb(var(--c-fg));
}
.rp-convo.is-private {
  border-style: dashed;
  border-color: rgb(var(--c-accent) / 0.7);
}
.rp-convo.is-private.is-on {
  border-style: solid;
  border-color: rgb(var(--c-accent));
  background: rgb(var(--c-accent) / 0.14);
}
.rp-convo.is-gone {
  opacity: 0.65;
}
.rp-row-roles {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  margin-top: 3px;
}
.rp-private-btn {
  position: relative;
}
.rp-private-btn:disabled {
  cursor: not-allowed;
  opacity: 0.4;
}
.rp-private-count {
  position: absolute;
  top: -5px;
  inset-inline-end: -5px;
}
.rp-head-role {
  margin-inline-end: auto;
}
.rp-pane {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
/* People in the room and music on: what plays comes first (on a phone it
   is all the screen holds); alone, the code to share does. */
.rp-pane.has-company > .rp-idle {
  order: -4;
}
.rp-pane.has-company > .rp-status {
  order: -3;
}
.rp-pane.has-company > .rp-now {
  order: -2;
}
.rp-pane.has-company > .rp-react {
  order: -1;
}

.rp-hero {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  padding: 10px 0 4px;
  text-align: center;
}
.rp-faces {
  display: flex;
  align-items: center;
}
.rp-face {
  display: grid;
  place-items: center;
  width: 58px;
  height: 58px;
  margin: 0 -8px;
  border-radius: 50%;
  border: 3px solid rgb(var(--c-elev));
  color: #fff;
  box-shadow: 0 10px 24px rgb(0 0 0 / 0.25);
}
.is-phone .rp-face {
  border-color: rgb(var(--c-panel));
}
.rp-face.is-a {
  background: linear-gradient(135deg, #7c5cff, #4f46e5);
  transform: rotate(-8deg);
}
.rp-face.is-b {
  z-index: 1;
  width: 72px;
  height: 72px;
  background: linear-gradient(135deg, rgb(var(--c-accent)), #0ea5e9);
}
.rp-face.is-c {
  background: linear-gradient(135deg, #f97316, #e11d48);
  transform: rotate(8deg);
}
.rp-lead {
  max-width: 340px;
  font-size: 15px;
  line-height: 1.5;
  color: rgb(var(--c-fg) / 0.72);
}
/* A short window (a laptop's): the boxes come up to where the eye is, clear
   of what the app shows at the bottom. */
@media (max-height: 720px) {
  .rp-backdrop:not(.is-phone) .rp-faces {
    display: none;
  }
  .rp-backdrop:not(.is-phone) .rp-hero {
    padding: 0;
  }
  .rp-backdrop:not(.is-phone) .rp-body {
    gap: 12px;
  }
}
/* A phone with its keyboard up (or on its side): the window's own head and
   gaps give way, so the box being typed in stays in sight above the keyboard. */
@media (max-height: 420px) {
  .is-phone .rp-head {
    height: 44px;
  }
  .rp-body.is-chat {
    gap: 8px;
  }
}
.rp-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.rp-label {
  font-size: 11.5px;
  font-weight: 750;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: rgb(var(--c-fg) / 0.55);
}
.rp-error {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 12px;
  border-radius: 12px;
  background: rgb(var(--c-danger) / 0.12);
  color: rgb(var(--c-danger));
  font-size: 13.5px;
  font-weight: 600;
}
.rp-big {
  flex-shrink: 0;
  min-height: 52px;
  justify-content: center;
  gap: 10px;
  font-size: 16px;
}
.rp-or {
  display: flex;
  align-items: center;
  gap: 12px;
  color: rgb(var(--c-fg) / 0.62);
  font-size: 12.5px;
  font-weight: 650;
}
.rp-or::before,
.rp-or::after {
  content: '';
  height: 1px;
  flex: 1;
  background: rgb(var(--c-tint) / 0.12);
}
.rp-name-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 6px 6px 6px 8px;
  border-radius: 14px;
  border: 1.5px solid rgb(var(--c-tint) / 0.14);
  background: rgb(var(--c-panel));
}
.rp-name-row:focus-within {
  border-color: rgb(var(--c-accent));
}
.rp-name-row.is-missing {
  border-color: rgb(var(--c-danger));
}
.rp-name-input {
  min-width: 0;
  flex: 1;
  height: 44px;
  border: 0;
  background: transparent;
  color: rgb(var(--c-fg));
  font-size: 16px;
  font-weight: 650;
  outline: none;
}
.rp-name-hint {
  font-size: 12.5px;
  color: rgb(var(--c-fg) / 0.55);
}
.rp-name-hint.is-bad {
  color: rgb(var(--c-danger));
  font-weight: 650;
}
.rp-join {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.rp-join-acts {
  display: flex;
  gap: 10px;
}
.rp-join-acts .btn,
.rp-join-acts .btn-accent {
  flex: 1;
  justify-content: center;
  gap: 8px;
  height: 48px;
}
[dir='rtl'] .rp-flip {
  transform: scaleX(-1);
}
.rp-tabs {
  position: sticky;
  top: -8px;
  z-index: 1;
  display: flex;
  flex-shrink: 0;
  gap: 4px;
  margin: -8px -4px 0;
  padding: 8px 4px 6px;
  background: rgb(var(--c-elev));
}
.is-phone .rp-tabs {
  background: rgb(var(--c-panel));
}
.rp-tab {
  display: flex;
  flex: 1;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-width: 0;
  height: 40px;
  border-radius: 999px;
  color: rgb(var(--c-fg) / 0.7);
  font-size: 14px;
  font-weight: 700;
}
.rp-tab.is-on {
  background: rgb(var(--c-fg));
  color: rgb(var(--c-panel));
}
.rp-badge,
.rp-count {
  min-width: 20px;
  padding: 1px 6px;
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 800;
  line-height: 18px;
  font-variant-numeric: tabular-nums;
}
.rp-badge {
  background: rgb(var(--c-accent));
  color: rgb(var(--c-accent-fg));
}
.rp-badge.is-mention {
  background: rgb(var(--c-danger));
  color: #fff;
}
.rp-count {
  background: rgb(var(--c-tint) / 0.12);
}
.rp-tab.is-on .rp-count {
  background: rgb(var(--c-panel) / 0.18);
}
.rp-now {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 16px;
  overflow: hidden;
  isolation: isolate;
  border-radius: 20px;
  border: 1px solid rgb(var(--c-tint) / 0.08);
  background: rgb(var(--c-tint) / 0.06);
}
.rp-now-glow {
  position: absolute;
  inset: -40%;
  z-index: -1;
  opacity: 0.32;
  filter: blur(48px) saturate(1.4);
  transform: scale(1.1);
  pointer-events: none;
}
[data-mode='light'] .rp-now-glow {
  opacity: 0.22;
}
.rp-now-song {
  display: flex;
  align-items: center;
  gap: 16px;
}
.rp-now-art {
  width: 104px;
  height: 104px;
  box-shadow: 0 10px 30px rgb(0 0 0 / 0.35);
  transition: transform 0.4s var(--ease-out);
}
.rp-now:not(.is-playing) .rp-now-art {
  transform: scale(0.94);
}
.rp-now-title {
  font-size: 17px;
  font-weight: 800;
  letter-spacing: -0.01em;
  line-height: 1.25;
}
.rp-now-sync {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  margin-inline-start: 6px;
  padding: 1px 7px 1px 5px;
  border-radius: 999px;
  background: rgb(var(--c-accent) / 0.16);
  letter-spacing: 0.02em;
  text-transform: none;
}
.rp-now-time {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 8px;
}
.rp-now-bar {
  position: relative;
  flex: 1;
  height: 4px;
  overflow: hidden;
  border-radius: 2px;
  background: rgb(var(--c-tint) / 0.16);
}
.rp-now-bar i {
  position: absolute;
  inset: 0 auto 0 0;
  border-radius: inherit;
  background: rgb(var(--c-accent));
  transition: width 1s linear;
}
.rp-now-clock {
  color: rgb(var(--c-fg) / 0.6);
  font-size: 11.5px;
  font-variant-numeric: tabular-nums;
}
.rp-now-faces {
  display: flex;
  margin-top: 8px;
  padding-inline-start: 6px;
}
.rp-now-face {
  display: grid;
  place-items: center;
  width: 24px;
  height: 24px;
  margin-inline-start: -6px;
  border-radius: 50%;
  border: 2px solid rgb(var(--c-elev));
  color: #fff;
  font-size: 10.5px;
  font-weight: 800;
}
.rp-now-face.is-more {
  background: rgb(var(--c-tint) / 0.3);
  color: rgb(var(--c-fg));
}
.is-phone .rp-now-face {
  border-color: rgb(var(--c-panel));
}
@media (max-width: 420px) {
  .rp-now-art {
    width: 84px;
    height: 84px;
  }
}
@media (prefers-reduced-motion: reduce) {
  .rp-now-art,
  .rp-now-bar i {
    transition: none;
  }
}
.rp-now-eyebrow {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 2px;
  color: rgb(var(--c-accent));
  font-size: 11.5px;
  font-weight: 800;
  letter-spacing: 0.06em;
  text-transform: uppercase;
}
.rp-eq {
  display: inline-flex;
  align-items: flex-end;
  gap: 2px;
  height: 11px;
}
.rp-eq i {
  width: 3px;
  border-radius: 2px;
  background: currentColor;
  animation: rp-eq 0.9s ease-in-out infinite alternate;
}
.rp-eq i:nth-child(2) {
  animation-delay: -0.3s;
}
.rp-eq i:nth-child(3) {
  animation-delay: -0.6s;
}
@keyframes rp-eq {
  from {
    height: 3px;
  }
  to {
    height: 11px;
  }
}
.rp-next {
  display: flex;
  align-items: center;
  gap: 10px;
}
.rp-next-n {
  width: 16px;
  color: rgb(var(--c-fg) / 0.45);
  font-size: 12.5px;
  font-weight: 700;
  text-align: center;
}
.rp-invite-hint {
  font-size: 12.5px;
  color: rgb(var(--c-fg) / 0.55);
  text-align: center;
}
.rp-life {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12.5px;
  color: rgb(var(--c-fg) / 0.6);
  text-align: center;
}
.rp-life.is-soon {
  color: rgb(var(--c-warn));
  font-weight: 650;
}
.rp-life.is-ended {
  color: rgb(var(--c-danger));
  font-weight: 650;
}
.rp-renew {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  border-radius: 999px;
  color: rgb(var(--c-fg) / 0.7);
  font-size: 13px;
  font-weight: 700;
}
.rp-renew:hover {
  background: rgb(var(--c-tint) / 0.08);
  color: rgb(var(--c-fg));
}
.rp-renew.is-strong {
  background: rgb(var(--c-accent));
  color: rgb(var(--c-accent-fg));
}

.rp-wait {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  padding: 40px 0;
  text-align: center;
}
.rp-orbit {
  position: relative;
  display: grid;
  place-items: center;
  width: 84px;
  height: 84px;
  border-radius: 50%;
  background: rgb(var(--c-accent) / 0.12);
  color: rgb(var(--c-accent));
}
.rp-orbit::after {
  content: '';
  position: absolute;
  inset: -6px;
  border-radius: 50%;
  border: 3px solid transparent;
  border-top-color: rgb(var(--c-accent));
  animation: rp-spin 1s linear infinite;
}
@keyframes rp-spin {
  to {
    transform: rotate(360deg);
  }
}
.rp-wait-title {
  font-size: 17px;
  font-weight: 750;
}
.rp-wait-hint {
  max-width: 300px;
  font-size: 13.5px;
  color: rgb(var(--c-fg) / 0.6);
}

.rp-code-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 18px 16px 14px;
  border-radius: 18px;
  background:
    radial-gradient(120% 140% at 0% 0%, rgb(var(--c-accent) / 0.22), transparent 60%),
    rgb(var(--c-tint) / 0.05);
  border: 1px solid rgb(var(--c-accent) / 0.25);
}
.rp-code {
  display: flex;
  gap: 14px;
  font-family: ui-monospace, 'SF Mono', 'Cascadia Mono', Consolas, monospace;
  font-size: 38px;
  font-weight: 850;
  letter-spacing: 0.18em;
  line-height: 1.1;
  user-select: text;
  -webkit-user-select: text;
}
.rp-code-acts {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 10px;
}
.rp-code-acts .btn,
.rp-code-acts .btn-accent {
  gap: 8px;
  min-height: 40px;
}
.rp-note {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 12px 14px;
  border-radius: 14px;
  background: rgb(var(--c-accent) / 0.1);
  color: rgb(var(--c-fg) / 0.85);
  font-size: 13.5px;
  line-height: 1.45;
}
.rp-note.is-warn {
  background: rgb(var(--c-warn) / 0.12);
}
.rp-status {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 11px 14px;
  border-radius: 14px;
  background: rgb(var(--c-tint) / 0.06);
  font-size: 14px;
  font-weight: 650;
}
.rp-status.is-good {
  color: rgb(var(--c-accent));
}
.rp-status.is-warn {
  color: rgb(var(--c-warn));
}
.rp-status.is-bad {
  color: rgb(var(--c-danger));
}
.rp-status.is-muted {
  color: rgb(var(--c-fg) / 0.65);
}
.rp-chip-btn {
  padding: 6px 12px;
  border-radius: 999px;
  background: rgb(var(--c-accent));
  color: rgb(var(--c-accent-fg));
  font-size: 13px;
  font-weight: 750;
}
.rp-react {
  display: flex;
  justify-content: space-between;
  gap: 6px;
}
.rp-emoji {
  display: grid;
  flex: 1;
  place-items: center;
  min-width: 0;
  height: 46px;
  border-radius: 14px;
  background: rgb(var(--c-tint) / 0.06);
  font-size: 22px;
  transition: transform 0.15s var(--ease-out);
}
.rp-emoji:hover {
  background: rgb(var(--c-tint) / 0.1);
}
.rp-emoji:active {
  transform: scale(1.25);
}
.rp-emoji:disabled {
  opacity: 0.5;
}
@media (max-width: 400px) {
  .rp-react {
    gap: 4px;
  }
  .rp-emoji {
    height: 40px;
    font-size: 19px;
    border-radius: 12px;
  }
}
.rp-section {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.rp-h {
  margin-bottom: 4px;
  font-size: 12px;
  font-weight: 750;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: rgb(var(--c-fg) / 0.55);
}
.rp-row {
  display: flex;
  align-items: center;
  gap: 12px;
  min-height: 54px;
  padding: 6px 4px;
  border-radius: 12px;
}
.rp-row.is-away {
  opacity: 0.55;
}
.rp-avatar {
  position: relative;
  display: grid;
  flex-shrink: 0;
  place-items: center;
  width: 38px;
  height: 38px;
  border-radius: 50%;
  color: #fff;
  font-size: 16px;
  font-weight: 800;
}
.rp-avatar-typing {
  position: absolute;
  right: -4px;
  bottom: -2px;
  display: flex;
  gap: 2px;
  padding: 3px 4px;
  border-radius: 999px;
  background: rgb(var(--c-elev));
  box-shadow: 0 1px 4px rgb(0 0 0 / 0.25);
}
.rp-avatar-typing i {
  width: 3px;
  height: 3px;
  border-radius: 50%;
  background: rgb(var(--c-fg) / 0.7);
}
.rp-row-name {
  font-size: 14.5px;
  font-weight: 650;
}
.rp-row-sub {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 12.5px;
  color: rgb(var(--c-fg) / 0.55);
}
.rp-crown {
  color: rgb(250 204 21);
}
.rp-small {
  min-height: 34px;
  padding: 0 14px;
  gap: 6px;
  font-size: 13px;
  white-space: nowrap;
}
.rp-switch {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 14px;
  border-radius: 14px;
  background: rgb(var(--c-tint) / 0.05);
  font-size: 14px;
  cursor: pointer;
}
.rp-hint {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  font-size: 13px;
  line-height: 1.45;
  color: rgb(var(--c-fg) / 0.6);
}
.rp-foot {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 4px;
}
.rp-foot .btn {
  flex: 1 1 auto;
  justify-content: center;
  gap: 8px;
  min-height: 44px;
}
.rp-danger {
  color: rgb(var(--c-danger));
}
.rp-modal-enter-active,
.rp-modal-leave-active {
  transition: opacity 0.18s ease;
}
.rp-modal-enter-from,
.rp-modal-leave-to {
  opacity: 0;
}
@media (prefers-reduced-motion: reduce) {
  .rp-live-dot,
  .rp-status-dot,
  .rp-orbit::after {
    animation: none;
  }
  .rp-eq i {
    animation: none;
    height: 8px;
  }
  .rp-modal-enter-active,
  .rp-modal-leave-active,
  .rp-emoji {
    transition: none;
  }
}
.rp-idle {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0 0 12px;
  padding: 10px 12px;
  border-radius: 12px;
  font-size: 13px;
  color: var(--text);
  background: color-mix(in srgb, var(--accent) 12%, transparent);
}
.rp-perm {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 8px 0;
  flex-wrap: wrap;
}
.rp-perm-name {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 14px;
  min-width: 0;
}
.rp-perm-level {
  font-size: 13px;
  color: var(--text-muted);
}
.is-phone .rp-perm {
  flex-wrap: nowrap;
}
.rp-perm-pick {
  display: inline-flex;
  flex-shrink: 0;
  align-items: center;
  gap: 6px;
  min-height: 40px;
  padding: 0 4px 0 12px;
  color: rgb(var(--c-fg) / 0.75);
  font-size: 14px;
  font-weight: 650;
  white-space: nowrap;
}
/* A phone's title bar has room for the title and who you are here; its role says
   it too when the connection has gone. */
.is-phone .rp-live {
  display: none;
}
.rp-row.is-press:active {
  background: rgb(var(--c-tint) / 0.08);
}
.rp-seg {
  display: inline-flex;
  padding: 2px;
  border-radius: 999px;
  background: var(--surface-2, rgba(127, 127, 127, 0.14));
}
.rp-seg-btn {
  padding: 5px 10px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
  color: rgb(var(--c-fg) / 0.7);
  transition: background 0.18s var(--ease-out), color 0.18s var(--ease-out);
}
/* What is set shows by more than colour: it stands out as a filled pill. */
.rp-seg-btn.is-on {
  color: rgb(var(--c-accent-fg));
  background: rgb(var(--c-accent));
}
</style>
