# 📞 CardPhone

Un vrai téléphone, avec son propre numéro, sur le **M5Stack CardputerZero** (Debian 13, Python 3).
Les appels et les **textos** passent par Internet (SIP) chez **voip.ms**, grâce au logiciel **baresip**.
Pillow dessine, `/dev/fb0` affiche, evdev lit le clavier.

> **English** — CardPhone turns the CardputerZero into a pocket phone with its own number: calls and
> texts over SIP (tested with voip.ms) through baresip, an incoming-call screen over the launcher,
> contacts, call history and the caller's region. Add your SIP account in Settings › SIP account.
> English and French. A headset is recommended (no echo cancellation yet). **Not for emergency calls.**

## Comment ça marche

```
 ton cellulaire ──► réseau téléphonique ──► voip.ms (montreal1) ──Internet──► baresip ◄──► daemon.py ◄──► app.py
                                            ton numéro (DID)                  (SIP+son)    (service)       (écran)
                                            → sous-compte 123456_xxx           port 5060   port 4444 →     socket Unix
```

- **baresip** parle SIP avec voip.ms et s'occupe du son (micro, haut-parleur, via PipeWire).
- **daemon.py** (le service `cardphone@<ton utilisateur>` du paquet, ou `cardphone.service` en développement) tourne dès l'allumage :
  il lance baresip et le relance s'il s'arrête ou si l'adresse IP change (clé Wi-Fi branchée/débranchée),
  écoute ses événements, note l'historique, et **ouvre l'écran d'appel à la sonnerie**.
  Il range aussi les **textos reçus** (baresip lui transmet les `MESSAGE` SIP de voip.ms), **envoie** ceux de
  l'appli (`sms.py`) et **ouvre la conversation** à l'arrivée d'un texto.
- **app.py** est l'appli : l'icône « CardPhone » de l'écran d'accueil, ou l'écran d'appel ou la conversation
  ouverts par le service.

**Le service** : le store n'accepte que les services *système* qui tournent sous un utilisateur normal.
Le paquet installe donc un modèle, `cardphone@.service` (`User=%i`), et l'active pour l'utilisateur du lanceur
(`cardphone@pi`, `cardphone@mcflir1`…). Il retrouve tout seul ta session (`/run/user/<uid>`, PipeWire pour le son).
`install.sh` (développement) installe plutôt un service utilisateur, `systemctl --user … cardphone`.

baresip n'accepte qu'**une** connexion de commande à la fois (module `ctrl_tcp`) :
c'est pour ça que l'appli passe par le service (socket Unix `$XDG_RUNTIME_DIR/cardphone.sock`)
au lieu de parler à baresip directement.

## Les écrans

| Écran | Ce qu'il fait | Touches |
|---|---|---|
| Téléphone | Connexion à voip.ms, numéro à composer (avec le contact ou la région du numéro tapé), appels manqués / dernier appel, textos non lus | `0-9` `+` `*` `#` composer · `Entrée` appeler · `T` texto · `A` en faire un contact · `⌫` effacer · `Esc` vider |
| Textos | Conversations, de la plus récente à la plus ancienne ; non lues en bleu | `↑` `↓` choisir · `Entrée` ouvrir · `N` nouveau texto · `A` en faire un contact · `⌫` ×2 supprimer la conversation |
| Conversation | Bulles : reçus à gauche, envoyés à droite (vert ; rouge si raté), heure ou « envoi… » ; compteur 160 caractères | lettres : écrire (`Maj` majuscules) · `Entrée` envoyer (ou renvoyer un raté) · `Fn`+`↑` `↓` défiler · `Esc` fermer (le brouillon reste) |
| Contacts | Carnet du Cardputer, par ordre alphabétique | `↑` `↓` choisir · `Entrée` appeler · `T` texto · `E` renommer · `⌫` ×2 supprimer |
| Historique | Appels reçus, manqués (rouge), refusés, sortants ; noms des contacts | `↑` `↓` choisir · `Entrée` rappeler · `T` texto · `A` en faire un contact |
| Réglages | Langue, **compte SIP**, **nom affiché** chez les gens que tu appelles, Ne pas déranger, écran d'appel à la sonnerie, ouverture des nouveaux textos, volume, redémarrer le service (la liste défile) | `↑` `↓` choisir · `Entrée` changer · `-` `+` volume |
| Appel | Qui appelle (contact, nom envoyé par voip.ms, ou numéro), numéro et **région** (« Montréal, QC », « Numéro sans frais », « France »), **historique de l'appelant** (« Nouveau numéro » / « 2 appels avant · dernier hier 14:32 »), chronomètre | `Entrée` répondre · `Esc` refuser / raccrocher · `M` micro · `↑` `↓` volume |

`←` `→` (ou `,` `/`) changent de page, `Esc` / `Q` quitte (hors appel).

**La région** vient de `regions.json` (650 Ko, fabriqué par `tools/build_regions.py` à partir de la bibliothèque
phonenumbers de Google) : ville pour beaucoup de numéros nord-américains (préfixe 1-514-987 → Montréal, QC),
sinon la province ou l'État, et le pays pour l'international. Tout est hors ligne. La bibliothèque complète
n'est utilisée que pour refaire ce fichier : chargée dans l'appli, elle prendrait 3 s et ~100 Mo de mémoire.

**Les contacts** sont dans `~/.config/cardphone/contacts.json`, rangés par numéro « normalisé » :
le même contact est reconnu en 15145550199, 5145550199 ou (514) 555-0199.

**Les textos** :
- **Réception** : voip.ms envoie chaque texto au sous-compte en `MESSAGE` SIP (portail : DID → SMS/MMS →
  « Lier les SMS reçus à ce DID vers un compte SIP »). baresip le transmet au service, qui le range.
  Si l'écran est libre (lanceur affiché), la conversation s'ouvre ; sinon un bandeau apparaît dans l'appli.
  Ouverte par le service, elle se referme seule après 90 s sans touche, et le texto ne compte comme lu
  qu'après une touche.
- **Envoi** : baresip 1.1.0 ne sait écrire qu'au « contact courant ». `sms.py` envoie donc lui-même le
  `MESSAGE` à voip.ms avec le sous-compte de `~/.baresip/accounts`. Le mot de passe ne voyage pas : on
  répond au défi de voip.ms par un MD5 (« digest »). voip.ms répond `202 Accepted`, puis livre le texto
  avec le **numéro d'appelant (CallerID) du sous-compte** comme expéditeur : ce doit être ton DID avec SMS.
- **Limites** : voip.ms ne livre qu'aux numéros **à 10 chiffres** du Canada et des États-Unis ;
  l'appli s'arrête à 480 caractères (3 SMS facturés). Pas de MMS (photos). Le clavier n'a pas d'accents.
  Les émojis reçus courants deviennent ☺ ☹ ♥ ou « ;) », la police du Zero n'ayant pas les autres.
- Essai à la main sur le Zero : `python3 ~/cardphone/sms.py -v 5145550199 "Bonjour"` (affiche la réponse
  de voip.ms).

**Le compte SIP** (Réglages → Compte SIP, ou `Entrée` sur l'écran Téléphone quand il n'y a pas de compte) :
- Trois champs : le **serveur** (pour voip.ms, `montreal1` suffit : l'appli ajoute `.voip.ms`), l'**utilisateur**
  (le sous-compte voip.ms, ex. `123456_zero`) et le **mot de passe** du sous-compte. `Entrée` passe au champ
  suivant puis enregistre ; `Fn`+`↑` `↓` ou `Tab` changent de champ.
- Le mot de passe s'affiche en points (le dernier caractère tapé reste visible une seconde). Laissé vide, le
  service garde l'actuel : l'appli ne le relit jamais (`account_get` dit seulement s'il y en a un).
- Le service (`account_set`) écrit la ligne du compte dans `~/.baresip/accounts` (en 600, l'ancien fichier
  copié dans `accounts.bak`), garde le nom affiché, puis relance baresip. L'écran montre ensuite
  « Connecté », « Refusé par le serveur » (`401` = utilisateur ou mot de passe) ou « Pas de réponse ».
- Interdits dans le mot de passe : `;` `<` `>` `"` et l'espace (ils casseraient la ligne du compte).
- Sur un Zero neuf, baresip crée sa config au premier lancement ; le service y ajoute ce qu'il lui faut
  (`ctrl_tcp` sur 127.0.0.1, un appel à la fois, le codec G.722).

**Le nom affiché** (Réglages → Nom affiché) : le nom que voient les gens que tu appelles.
- baresip l'envoie devant le compte (`From: "Super Tapoche" <sip:…>`). Il le lit dans la ligne du compte de
  `~/.baresip/accounts` : le service y change seulement le nom (le mot de passe ne bouge pas), puis relance
  baresip (après l'appel en cours, s'il y en a un). Vide = aucun nom.
- 15 caractères au plus (plusieurs opérateurs canadiens coupent au-delà), sans accents ni guillemets.
- Essais de décembre 2026 vers un cellulaire canadien : le nom passe par la route **Value** du sous-compte,
  mais **pas** par la route Premium (préfixe `0441`, qui force Premium pour un appel). Pour le numéro, le
  sous-compte doit rester sur « **Utiliser un de mes DIDs** » : avec « J'utilise un système capable de
  transmettre son propre identification », le Cardputer envoie son nom de sous-compte comme numéro et
  voip.ms refuse tous les appels (`503 Service Unavailable`).
- Le téléphone de l'autre personne garde le dernier mot : un contact enregistré chez elle remplace le nom,
  et certains téléphones n'affichent jamais de nom.

## Installation

**Depuis l'App Store du Zero** : installe CardPhone (baresip s'installe avec), ouvre-le, puis `Entrée` pour
ajouter ton compte SIP.

**Chez voip.ms** : un numéro (DID) dirigé vers un sous-compte SIP, sur le **même serveur** (POP) que celui
où le Cardputer se connecte (sinon l'appelant entend « occupé »). Pour les textos : SMS activé sur le DID et
lié au sous-compte. Le sous-compte doit garder « Utiliser un de mes DIDs » comme numéro d'appelant.

**Version de développement** (depuis ce dossier, sur un PC Windows) :
1. **baresip** sur le Zero : `sudo apt install --no-install-recommends baresip-core`
2. **L'adresse du Zero** : écris-la dans `deploy.hosts.txt` (une ligne `utilisateur@adresse`, ex.
   `pi@cardputer.local` ; ce fichier reste sur ton PC).
3. **Envoyer le code** : double-clique sur `deploy.cmd` (copie vers `~/cardphone`).
4. **Installer** (icône + service) : sur le Zero, `bash ~/cardphone/install.sh`
5. **Le compte** : dans l'appli (Réglages → Compte SIP), ou dans un terminal avec
   `bash ~/cardphone/setup_voipms.sh` (le mot de passe ne s'affiche pas).

Ensuite, à chaque modification : `deploy.cmd` (il relance le service tout seul).
Pour tout retirer : `bash ~/cardphone/uninstall.sh` (l'historique et `~/.baresip` restent).

## Fichiers

```
app.py ──── App : pages, écran d'appel, touches ; --call (sonnerie), --sms NUMÉRO (texto reçu), --preview (PC)
   │──► pages.py      Téléphone, Contacts, Historique, Réglages, NameEditor (fiche contact), CallView (écran d'appel)
   │──► account_page.py  AccountEditor : l'écran « Compte SIP » (serveur, utilisateur, mot de passe)
   │──► sms_pages.py  Textos (liste des conversations), ConversationView (bulles, écriture, nouveau texto)
   │──► ui.py         couleurs, polices, cadre, boutons, flèches d'appel, listes
   │──► keys.py       clavier evdev, touche -> action ou chiffre
   │──► i18n.py       traductions : anglais (dans le code) -> fr
   └──► display.py / system.py   écran (framebuffer), pause du lanceur, batterie
daemon.py ── service : baresip + ctrl_tcp + historique + textos + socket Unix + ouverture de l'appli
sms.py ────── envoi d'un texto : MESSAGE SIP + digest vers voip.ms (utilisé par le service)
common.py ── partagé : chemins, JSON, client de la socket, mise en forme et clé des numéros
contacts.py ─ carnet de contacts (~/.config/cardphone/contacts.json)
region.py ─── région d'un numéro (regions.json)
setup_voipms.sh   écrit le compte voip.ms dans ~/.baresip/accounts et teste la connexion (sans l'appli)
deploy.ps1/.cmd   envoie le code au Zero (adresses dans deploy.hosts.txt, hors dépôt)
packaging/build_deb.sh   fabrique le paquet .deb du store
tools/fbshot.py   captures de l'écran du Zero (store, vérification à distance)
tools/build_regions.py   refait regions.json (sur un Linux avec python3-phonenumbers)
```

Données sur le Zero :

| Fichier | Contenu |
|---|---|
| `~/.baresip/accounts` | le compte SIP (mot de passe compris, lisible par toi seul) ; copie de l'ancien : `accounts.bak` |
| `~/.baresip/config` | config de baresip ; le service y ajoute `ctrl_tcp`, `call_max_calls 1` et le codec G.722 (copie : `config.cardphone-backup`) |
| `~/.local/share/cardphone/history.json` | l'historique (300 appels max) |
| `~/.local/share/cardphone/messages.json` | les textos reçus et envoyés (1000 max) |
| `~/.config/cardphone/settings.json` | langue, Ne pas déranger, ouvertures automatiques |
| `~/.config/cardphone/contacts.json` | les contacts |
| `~/.cache/cardphone/baresip.log` | ce que raconte baresip (refait à chaque démarrage) |

## Tester sur le PC

```powershell
python app.py --preview build\preview --lang fr
```

→ `build\preview\` (taille réelle) et `build\preview\x2\` (agrandies), avec des appels d'exemple.
Les captures du store (`screenshots\`, en anglais) viennent de `--lang en`.

## Dépannage

| Symptôme | Où regarder |
|---|---|
| « Refusé par le serveur » (Compte SIP) | `401`/`403` : utilisateur ou mot de passe du sous-compte. Retape le mot de passe (`Entrée` → corriger) |
| « Non connecté » | `journalctl -u 'cardphone@*' -f` (paquet) ou `journalctl --user -u cardphone -f` (développement), puis `cat ~/.cache/cardphone/baresip.log` (mot de passe ? serveur ?) |
| Ça sonne occupé chez l'appelant | voip.ms : le DID est-il routé vers le bon sous-compte, sur le même serveur ? |
| Ça ne sonne pas sur le Zero | `python3 ~/cardphone/daemon.py --status` : `registered` doit être `true` |
| L'écran d'appel n'apparaît pas | une autre appli garde le clavier : quitte-la, l'écran apparaît tant que ça sonne |
| Son dans un seul sens | la box modifie peut-être le SIP (« SIP ALG ») : la désactiver, ou passer en TLS + SRTP chez voip.ms |
| L'appelant s'affiche « Numéro masqué » | le numéro est caché par l'appelant (ou voip.ms ne le transmet pas) |
| Aucun texto reçu | portail voip.ms : SMS activé sur le DID et lié au sous-compte SIP ; le journal du service doit montrer « Texto reçu de … » |
| Texto « envoyé » mais jamais arrivé | `sms.py -v` : `202` = voip.ms l'a pris. Vérifie le CallerID du sous-compte (= ton DID avec SMS) et le journal SMS du portail |
| Texto « non envoyé » | le code est dans le bandeau : `401`/`403` = mot de passe ou compte, « pas de réponse » = réseau |
| Tous les appels sortants refusés (`503`), la réception marche | portail : sous-compte → « Numéro d'identification de l'appelant » doit être « Utiliser un de mes DIDs » avec ton DID choisi, puis « appliquer les changements » |
| Le nom affiché n'apparaît pas | route Canada du sous-compte sur Value (pas Premium) ; l'autre téléphone affiche-t-il des noms ? A-t-il ton numéro dans ses contacts ? |
| Le lanceur reste figé après un plantage | `pkill -CONT -f APPLaunch` |

## Limites (version 0.4.1)

- **Pas pour les appels d'urgence** : ne compte pas sur CardPhone pour appeler le 911 (Wi-Fi, batterie,
  adresse non transmise). Chez voip.ms, le service 911 se configure à part, sur le DID.
- **Pas d'annulation d'écho** : prends un casque. Le module WebRTC de PipeWire allumé en permanence
  abîmait les sons du lanceur (milliers de décrochages) ; il faudra l'activer **seulement pendant les appels**
  et vérifier avec `pw-top`.
- **Par-dessus une autre appli** : la sonnerie retentit, mais l'écran d'appel attend que tu quittes l'appli
  (elle garde le clavier, on ne peut pas le lui reprendre).
- **Batterie** : en attente avec le Wi-Fi allumé, compter environ 2 h 30. Branché, aucun souci.
- Pas de touches DTMF pendant un appel (menus vocaux), pas de répondeur sur le Zero
  (la messagerie vocale de voip.ms fonctionne si tu l'actives sur le DID).

## Nouvelle version et store

1. Change le numéro à deux endroits : `app-builder.json` et `SettingsPage.VERSION` (`pages.py`).
2. Captures du store : `python app.py --preview build\preview --lang en`, puis copie les 6 images choisies
   (`store.screenshots` de `app-builder.json`, 320×170) dans `screenshots\`.
3. `deploy.cmd`, puis sur le Zero : `bash ~/cardphone/packaging/build_deb.sh` → `build/cardphone_<version>_arm64.deb`
4. Pour tester le paquet, retire d'abord la version de développement (`uninstall.sh`), puis
   `sudo dpkg -i ~/cardphone/build/cardphone_<version>_arm64.deb`. Le service tourne alors depuis
   `/usr/share/APPLaunch/lib/cardphone` : `deploy.cmd` ne le change plus. Pour revenir au développement :
   `sudo dpkg -r cardphone`, puis `bash ~/cardphone/install.sh` (tes réglages, ton compte et l'historique restent).
5. Publie avec `czdev` ([AppBuilder](https://github.com/CardputerZero/AppBuilder)) :
   `./czdev login`, puis `./czdev publish --deb build/cardphone_<version>_arm64.deb`. Le store vérifie la
   fiche (catégories de sa liste, captures 320×170, pas de `TODO`). La **première** version attend une courte
   vidéo de l'appli sur un vrai Zero, postée dans la demande de publication ; les suivantes passent seules.

## Licence

MIT (voir `LICENSE`). `regions.json` est tiré des données de
[libphonenumber](https://github.com/google/libphonenumber) de Google (licence Apache 2.0).
