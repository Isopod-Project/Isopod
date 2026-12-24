# Glossary

The words Isopod uses, in the dashboard, the docs and the code.

## Group

A named section of the dashboard that servers are sorted into. A server is in one group or in none. Groups only exist in Isopod: they have nothing to do with where a server's files are.
_Avoid_: folder, category

**Ungroup**: remove a group and keep its servers.
_Avoid_: dissolve, delete a group

## Files

The view of what's on disk, with **Files** for one server and **All Files** for every server at once.
_Avoid_: folders, file manager, global browser

## Folder

A directory on disk, such as `mods` or the one a server is in. Never a group.

## Server pack

The archive a CurseForge modpack's author publishes for servers, next to the **client pack** that players install.
_Avoid_: server files, server version

## User

Someone who can log in to the dashboard, set up under **Settings → Users**. The people who play on a server are **players**, also in its User Management tab.
_Avoid_: member, account (for the person)

**Owner**: the admin who set Isopod up. Nobody else can change or delete that login.

## Role

What kind of user someone is: **Admin** (everything), **Operator** (chosen permissions on chosen servers) or **Viewer** (only looks). A Minecraft operator is something else: a player with `/op` on one server. Write "Minecraft operator" where both could be meant.

**Permission**: one of the things an Operator can be allowed on a server, such as **Start and stop**.

## World

The folder a server saves its map and players in, with all its **dimensions**. A server can have several, and plays the one that's **in use**.
_Avoid_: level, save, map

**Reset a dimension**: delete The Nether or The End of a world, so the server makes it anew.
_Avoid_: regenerate, wipe

## Hostname

The name Java players enter to join a server, such as `smp.example.com`, without a port. A server has at most one. The **proxy** listens on one port for all of them and passes players on.
_Avoid_: domain (that's `example.com`), subdomain, URL

## Datapack

A `.zip` file or folder in a Java world that changes recipes, loot, terrain and such without a mod. It belongs to one world. Bedrock has **add-ons** instead.
_Avoid_: data pack
