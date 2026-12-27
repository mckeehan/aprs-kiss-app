# Location on the iPhone and iPad

How APRS & Packet uses your iPhone's location, what each setting does, and what to expect from the battery. Everything here applies to the iPad too.

You don't need the [Technical details](#technical-details) at the end to use the app. They are there for the curious, and links point to them where they explain more.

## Recommended settings

**For sending your position while you drive, ride or walk:**

| Where | Setting | Choose |
|---|---|---|
| iPhone Settings › Privacy & Security › Location Services › APRS & Packet | Allow Location Access | **While Using the App** |
| The same screen | Precise Location | **On** |
| App: Settings › Station › your profile | My position from | **GPS** |
| App: Settings › Station › your profile | Moving (tracker on) | **SmartBeaconing** |
| App: Settings › App | Keep running in the background | **On** |
| App: Settings › Tracker | More accurate | **Off** |

Then hold the position button in the top bar and choose **Start the tracker**.

**For the longest battery life when you aren't sending your position:** pause the tracker. If you don't need to receive anything while the phone is locked, switch off *Keep running in the background* too.

## Allowing the app to use your location

The app asks for permission the first time it needs your location. Choose **Allow While Using App**. The app never asks for "Always", and doesn't need it, even to run with the phone locked.

**Leave Precise Location on.** With it off, iOS tells the app only roughly where you are, often several kilometres out. The app can't tell, and gives no warning: your position goes out on the air as if it were exact. If you want others to see only a rough position, use *Settings › My Location › Position privacy* in the app instead. It marks the position as approximate for everyone who receives it. ([More about Precise Location](#precise-location-off))

## Turning the GPS on and off

Tap the **TNC**, **IS** or satellite (**GPS**) lamp in the top bar to open **Connections**. The GPS has its own switch there. It takes effect at once, is remembered the next time you open the app, and leaves your radio and internet connections alone.

With the GPS off:
- The app uses the position typed into your profile. If there is none, it has no position for you.
- The tracker can't send. If it was running, it waits, and carries on when you switch the GPS back on.
- The satellite lamp disappears from the top bar. Tap the **TNC** lamp to get back to the switch.
- If *Keep running in the background* is on, iOS still shows that the app is using your location. The app needs that to stay awake, but ignores the positions it gets. ([Why](#why-the-app-needs-location-to-stay-awake))

The switch belongs to the active profile. It does the same as *My position from* in *Settings › Station*.

## Using the app with the phone locked or another app open

**Keep running in the background** (*Settings › App*) decides what happens when the app is off screen.

| | Setting off | Setting on |
|---|---|---|
| Receiving, messages, APRS-IS | Stop within seconds | Keep going |
| The tracker | Stops, and sends again when you open the app | Keeps going |
| Blue location indicator | No | Yes, the whole time |
| Battery use off screen | Practically none | Some; most while the tracker runs |

Good to know:
- **The blue indicator is normal.** iOS shows it whenever an app follows your location off screen.
- **Don't swipe the app away** in the app switcher while you want it to run. That closes it, and the tracker stops. Just go to the Home Screen or lock the phone.
- **To stop it completely,** use **Quit** at the bottom of the ☰ menu.
- **Lost connections come back by themselves.** If the radio or the internet drops out for a while, the app reconnects without being opened.
- **BBS SERVER is the exception.** In that mode the app doesn't use your location, so iOS stops it when it leaves the screen.

**Don't turn Location Services off while the tracker runs off screen.** iOS pauses the app soon afterwards, and turning the location on again doesn't wake it. The tracker stays stopped until you open the app, and then goes on by itself.

### The "Tracker stopped" notification

If iOS pauses the app while the tracker runs off screen, or the app loses the location, a **Tracker stopped** notification appears about 5 minutes later. Tap it to open the app; the tracker then goes on.

- The app asks for permission to send notifications the first time the tracker runs with *Keep running in the background* on. Choose **Allow**, or you won't be told.
- The notification can't restart the tracker by itself. Only opening the app does.
- It also comes if you swipe the app away with the tracker on, because that stops the tracker too. *Quit* and pausing the tracker don't trigger it. ([How it works](#how-the-notification-works))

## The tracker

The tracker sends your position again and again while it runs. Hold the position button in the top bar to start or pause it. The same menu shows its state and when the next position goes out.

The button is **green** while the tracker is working, and **amber** while it waits for a GPS position or can't send because transmitting is off.

The first position after you start it may take up to 30 seconds, because the app waits for a good GPS position.

### When it sends

You choose this for each profile, under **Moving (tracker on)** in *Settings › Station*:
- **Fixed interval:** every so many minutes, whether you move or not. The default is 2 minutes.
- **SmartBeaconing:** more often the faster you go, at once when you turn a corner, and only once in a while when you stand still. That is every 60 minutes unless you change *Standing still, once in* in *Settings › Tracker*.

With the tracker off, **Stationary (tracker off)** in the same place decides: *Only when I send it*, or *Fixed interval* for a regular beacon every 10 minutes or more. **My position from** applies to both. The tracker needs the GPS, so a profile with a fixed position can't use it.

If you have more than one profile, **Start the tracker when I switch to this profile** does what it says. Switching to a profile where it isn't ticked stops the tracker.

### Travel types

With SmartBeaconing, **I travel** sets how the tracker behaves. *On foot*, *By bike* and *By car* come with the app and can't be changed. For anything else, such as a motorcycle or a boat, make your own in *Settings › SmartBeaconing*: copy an existing type or start a new one, give it a name, and pick it under *I travel*.

The **slow speed** of a travel type matters most for location. Below it, the app treats you as standing still: it sends rarely, and may rest the GPS while the app is on screen. If your own type seems to miss slow movement, lower its slow speed.

### More accurate

This setting (*Settings › Tracker*) makes a difference **only while the app is on screen**:
- **Off** (the default): the GPS rests when it isn't needed, which saves battery. It comes back shortly before the next position is due and, with SmartBeaconing, once you move. While it rests, your place on the map can be off by about 100 m.
- **On:** the GPS runs the whole time, so the map follows you closely.

Off screen, the tracker always uses the full GPS, whichever you choose. ([Why](#why-the-settings-cant-change-off-screen))

With the default fixed interval of 2 minutes the GPS doesn't rest either. It needs an interval of 3 minutes or more, or SmartBeaconing. ([When exactly it rests](#when-the-gps-rests))

### Offers to start or stop it

- **You seem to be driving:** with the tracker off, the app offers to start it.
- **You have stood still for 1.5 hours:** with the tracker on, the app offers to switch it off. Until you accept, it keeps sending your position, even if the phone lies still and iOS reports nothing new. Once it's off, the app stops sending your position by itself until you start the tracker again. The exception is a profile with *Stationary (tracker off)* set to *Fixed interval*, which goes back to its regular beacon. It can still go out when you tap the position button, or as an answer when another station asks for it (*Answer APRS queries* in *Settings › Messaging*, on by default).

The driving offer needs about a minute of really moving, so picking up the phone at home doesn't trigger it.

On the iPhone neither offer can reach you as a notification. It waits in the app until you open it. The driving offer is dropped if the drive is over by then. Both can be switched off in *Settings › Tracker*.

## What uses the battery

From most to least. Actual battery use hasn't been measured; this follows from what the app asks of the phone.

| What you're doing | GPS |
|---|---|
| Tracker or navigation running, app off screen | On all the time |
| Tracker running, app on screen, *More accurate* on | On all the time |
| Tracker running, app on screen, *More accurate* off | Rests when it can |
| Tracker paused, *Keep running in the background* on | Off; rough position from Wi-Fi and the mobile network |
| GPS switched off in Connections, *Keep running in the background* on | Off; the least iOS allows |
| App off screen, *Keep running in the background* off | Off; the app is asleep |

With the tracker paused and *Keep running in the background* **off**, the GPS does run while you have the app on screen, as in any map app.

To save battery during a long stop, pause the tracker. That matters most when the phone is in your pocket.

## If something isn't right

| What you see | What to check |
|---|---|
| The tracker button is amber | Hold it to read why: no GPS position yet, or transmitting (TX) is off. TX is off each time the app starts, unless you've set it to come on by itself. |
| "Not allowed to use the location" | iPhone Settings › Privacy & Security › Location Services › APRS & Packet: choose *While Using the App*. |
| "The phone's location is switched off" | Turn on Location Services in iPhone Settings › Privacy & Security. |
| Your position is kilometres off | Turn on Precise Location. |
| Your position on the map is about 100 m off, or moves in steps | The GPS is resting. Start the tracker, or turn on *More accurate* if it's already running. |
| There's no satellite lamp in the top bar | The GPS is switched off. Tap the TNC lamp and switch it on. |
| A "Tracker stopped" notification | Tap it to open the app. If it comes again, check that Location Services is on. |
| Your track has a gap | Check that *Keep running in the background* is on, and that the app wasn't swiped away or Location Services turned off. |
| The tracker sends too rarely while you move slowly | Pick a slower travel type, or lower the slow speed of your own. |

---

## Technical details

This section describes version 2.16.1 beta. Since 2.16.0 these changed how the app uses location: the notification when the tracker has stopped ([#129](https://github.com/michalsiman/aprs-kiss-app/pull/129)), separate profile settings for the tracker off and on ([#130](https://github.com/michalsiman/aprs-kiss-app/pull/130)), and the last position staying in use while the phone lies still ([#131](https://github.com/michalsiman/aprs-kiss-app/pull/131)). It comes from reading `phone_gps.py`, `ios_notify.py`, `links_ui.py`, `app.py`, `tracker.py`, `drivedetect.py`, `engine.py` and `pyproject.toml`.

### The four location modes

iOS has no "every N seconds" option. The app asks for an accuracy and a distance filter ("report only after moving this far"). `ios_settings()` picks one of these:

| Mode | Accuracy asked | Distance filter | In practice |
|---|---|---|---|
| **Full GPS** | HIGH | 0 m | GPS on. About one position a second while you move, with speed and course; few or none while the phone lies still |
| **Calm** | MEDIUM (~100 m) | 25 m | Mostly Wi-Fi and mobile network, usually no speed |
| **Saving** | MEDIUM (~100 m) | 100 m | The same, less often. On screen only |
| **Idle** | LOWEST (~3 km) | 1000 m | Only keeps the app awake; the positions are thrown away |

### Which mode is used when

"Background" is *Keep running in the background*. Navigation counts as the tracker running, except that it never uses Saving.

| GPS | Background | Tracker | On screen | Off screen |
|---|---|---|---|---|
| on | off | paused | Full GPS | App suspended |
| on | off | running, More accurate on | Full GPS | App suspended |
| on | off | running, More accurate off | Full GPS or Saving | App suspended |
| on | on | paused | Calm | Calm |
| on | on | running, More accurate on | Full GPS | Full GPS |
| on | on | running, More accurate off | Full GPS or Saving | Full GPS |
| off | off | any | None | App suspended |
| off | on | any | Idle | Idle |

"GPS off" means the switch in Connections, or a profile with a fixed position. The switch sets the active profile's position source to the typed-in one and stores `gps_off`, so a phone with no typed-in position doesn't turn the GPS back on at the next start.

A suspended app can still be woken for short moments by a Bluetooth LE radio (the `bluetooth-central` background mode). That doesn't keep the tracker running.

### Why the app needs location to stay awake

iOS suspends most apps seconds after they leave the screen. An app that follows the location, with the `location` background mode, may keep running. So with background running on, the app always follows the location, in Idle mode if it has no use for the positions. It also asks iOS never to pause the updates when you stand still, because a paused app is suspended until you open it. BBS SERVER mode doesn't follow the location at all.

### Why the settings can't change off screen

Changing the accuracy means starting the location stream again. With the "While Using the App" permission, iOS allows that only while the app is on screen. On a test drive, a stream restarted off screen stayed stopped, iOS suspended the app, and the track had a hole.

Since 2.14.0 ([#109](https://github.com/michalsiman/aprs-kiss-app/pull/109)) the app takes its off-screen settings just before it leaves the screen, and keeps them until it is back. With the tracker running that is always Full GPS, even when nothing can be sent at that moment, because sending may become possible while the app is off screen.

### After a location error

If the location stream reports an error off screen, such as Location Services being switched off, the app leaves the stream running, because iOS would refuse a new one there. The last position isn't used again, since you may have moved. The stream is started again as soon as the app is on screen, unless positions have come back by then.

### How the notification works

A suspended app can't tell you anything, so the notification is set beforehand. While the tracker runs off screen with *Keep running in the background* on, the app keeps one waiting 5 minutes ahead and puts it off about every minute. When the app no longer runs, or runs without a location, nobody puts it off and iOS shows it. So it comes 4 to 5 minutes after the app last put it off. It is taken back when you open the app or when positions come again.

### When the GPS rests

With the tracker running, *More accurate* off and the app on screen, `precise_due()` is checked every few seconds. The app uses Full GPS when any of these is true, and Saving otherwise:
1. No position has been sent since the tracker started.
2. There is no usable position yet.
3. The interval is shorter than 3 minutes. For SmartBeaconing this means the standing interval, which is always longer.
4. The next position is due within 45 seconds.
5. SmartBeaconing, and movement was seen in the last 2 minutes. Movement means a GPS speed at or above the travel type's slow speed: 2 km/h on foot, 4 by bike, 8 by car, or your own value. In Saving, where there is no speed, it means being more than 100 m, plus the error of both positions, from where Saving began.

If nothing can be sent at all (transmitting off and no beaconing over a connected APRS-IS, or TAK or the network KISS server is on), the app uses Saving whatever this list says.

| Tracker setting | On screen, More accurate off |
|---|---|
| Fixed, 2 minutes (default) | Full GPS all the time |
| Fixed, 10 minutes | Saving for about 9¼ minutes, then Full GPS for the last 45 seconds |
| SmartBeaconing, parked | Saving, with Full GPS for 45 seconds before each standing position |
| SmartBeaconing, moving | Full GPS all the time |
| SmartBeaconing, stopped in traffic | Full GPS for 2 minutes after you slow down, then Saving until you've moved on by 100 m or more |

### SmartBeaconing intervals

- **Below the slow speed:** the longer of *Standing still, once in* and the travel type's own interval at the slow speed. A position also goes out if you turn out to be more than 500 m from the last one.
- **Between the slow and fast speeds:** the interval shortens as you go faster.
- **At or above the fast speed:** the travel type's interval at the fast speed.
- **On a turn:** at once, but no sooner than the type's wait between turns.

Your own types can't go below 1 minute between positions, or 15 seconds after the last position for a turn.

### How old a position may be

- A position counts as current for 10 minutes. After that the tracker waits for a new one, and a regular beacon uses the typed-in position.
- In Calm and Saving, silence means you haven't moved. After 5 minutes without a report the app uses the last position again, without speed or course, so it doesn't expire.
- In Full GPS, iOS also goes quiet while the phone lies still. An iPhone log showed no new position for two hours, and the tracker stopped sending until the phone moved. Since 2.16.1 beta, with *Keep running in the background* on, the app uses the last position again here too. It doesn't in these cases, until the next position comes:
  - The last position was taken at 3 km/h or more: you may be in a tunnel or a garage.
  - iOS had suspended the app since.
  - The location stream reported an error since.
- The first position after the tracker starts waits up to 30 seconds for one accurate to 50 m, then the best available goes out. Later ones don't wait.

### Precise Location off

- Accuracy is in the kilometres, updates are rare, and there is no speed or course, whatever the app asks for.
- SmartBeaconing never sees you moving, so it sends at its standing interval, or when the rough position jumps by more than 500 m.
- *More accurate* has no effect.
- Updates can be more than 10 minutes apart. In Full GPS mode the app then uses the last rough position again, as if you were standing still, even if you are moving.
- The app could detect this through geolocator's `getLocationAccuracy()`, but doesn't today.

### What has been tested

- **Drives with the app off screen:** the tracks had no gaps. The longest had the app off screen for about six hours.
- **Radio and internet lost and found again off screen:** both came back by themselves, and the tracker went on sending.
- **SmartBeaconing with a travel type of your own:** a real drive behaved as its values say.

- **Location Services turned off and on with the app off screen:** the tracker didn't come back by itself. The *Tracker stopped* notification came, on an iPhone.
- **An iPhone lying still overnight with the tracker on,** about 7½ hours off screen: a position went out about every 15 minutes, the interval set for standing, with no gaps. iOS kept sending new positions that night, so this doesn't prove the fix for a silent iPhone.

### Open points

1. **Precise Location off gives no warning.**
2. **The default fixed interval of 2 minutes never rests the GPS.** Only 3 minutes or more does.
3. **Battery use has not been measured.**
