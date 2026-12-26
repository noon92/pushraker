-- SPDX-License-Identifier: GPL-3.0-or-later
-- SPDX-PackageHomePage: https://github.com/noon92/pushraker
--
-- pushraker on the printer screen (HelixScreen): its settings, as the page
-- "Notifications" and a home tile.
--
-- To remove it by hand: delete the folder this file is in
-- (helixscreen/plugins/pushraker, beside printer.cfg) and restart
-- HelixScreen. Nothing else on the printer belongs to it. How to remove the
-- rest of Pushraker: docs/guide.md, "Removing a printer".
--
-- Two tabs, each a list where a tap opens the setting's options; picking
-- one saves it right away:
--
--   Notifications  every notification this printer can send (print
--                  started, paused, complete, errors, ...), in the web
--                  page's groups: off, or on with a priority, and email
--                  on or off when an email destination is set up. The
--                  list is whatever
--                  server.pushraker.get_config says (meta.rows), so
--                  notifications added in later releases show up here
--                  without a change to this plugin. Saved with
--                  server.pushraker.post_config, which merges a partial
--                  update ({rows = {<id> = {enabled, priority, email}}})
--                  over the stored settings. "Email" is the email
--                  accounts among a notification's destinations (its
--                  row's "to"), "Push" all the others.
--   General        notifications on or off as a whole, each destination
--                  (where notifications go: a push service, an email
--                  account, a webhook): set up or not, and a test send
--                  (server.pushraker.test). One that an earlier version
--                  of this screen turned off can be turned on again.
--
-- pushraker on the printer answers on Moonraker as server.pushraker.*;
-- pushraker on another computer (standalone) answers through Moonraker as
-- an agent: server.extensions.request {agent = "pushraker", method =
-- "get_config"}. call() tries the first, then the second.
--
-- What needs typing (destinations and their credentials, message
-- templates, custom notifications) stays on the web settings page.

-- This screen's texts in pushraker's language: filled in (key -> text)
-- when pushraker adds this plugin; empty is English
local TEXTS = {}

-- A text: its translation, else the English, with {name} filled in
local function T(key, english, vars)
    local s = TEXTS[key] or english
    return (s:gsub("{([%w_]+)}", function(k)
        if vars and vars[k] ~= nil then return tostring(vars[k]) end
    end))
end

local PRIORITIES = {"min", "low", "default", "high", "max"}
local PRIORITY_NAMES = {
    min = T("helixscreen.screen.priority.min", "min"),
    low = T("helixscreen.screen.priority.low", "low"),
    default = T("helixscreen.screen.priority.default", "default"),
    high = T("helixscreen.screen.priority.high", "high"),
    max = T("helixscreen.screen.priority.max", "max"),
}
local function priority_name(p) return PRIORITY_NAMES[p] or tostring(p) end
-- The web page's group names; a group not listed here shows its own name
local GROUP_LABELS = {
    print = T("helixscreen.screen.group.print", "Print"),
    fault = T("helixscreen.screen.group.fault", "Faults"),
    chamber = T("helixscreen.screen.group.chamber", "Chamber temperature"),
    filaments = T("helixscreen.screen.group.filaments", "Filaments"),
}
-- Spoolman's rows and the backup spools' rows: one group, as on the web page
local FILAMENT_GROUPS = {spoolman = true, refill = true, filament = true}
local WEB_HINT = T("helixscreen.screen.hint",
    "Destinations, messages and custom notifications: pushraker's web settings page.")

local s_tab = helix.subject.int("tab", 0)
local s_status = helix.subject.string("status", "")
local s_hint = helix.subject.string("hint", WEB_HINT)
local s_tile = helix.subject.string("tile_line", "-")
local s_choose_title = helix.subject.string("choose_title", "")
local s_choose_text = helix.subject.string("choose_text", "")

local cfg = nil       -- server.pushraker.get_config
local page = nil      -- the overlay handles
local chooser = nil
local choosing = nil  -- {title, text, options = {{key, label}}, current, apply}
local saving = false

-- helix.moonraker.call answers with the result on some builds and the whole
-- JSON-RPC message on others.
local function unwrap(res)
    if type(res) == "table" and type(res.result) == "table" then return res.result end
    return res
end

local function rpc(method, params)
    -- No params at all rather than an empty table (which could go out as [])
    local res, err
    if params == nil then
        res, err = helix.moonraker.call(method)
    else
        res, err = helix.moonraker.call(method, params)
    end
    if res == nil then return nil, tostring(err or T("helixscreen.screen.no_answer", "no answer")) end
    return unwrap(res)
end

-- Which pushraker this screen talks to: the one that added this plugin
-- (written in when it was added). "pushraker" is the printer's own, tried
-- on the printer first; any other name is a standalone one, reached
-- through Moonraker's agents only.
local AGENT = "pushraker"

-- pushraker's own call: on the printer (server.pushraker.<name>), else
-- relayed to pushraker on another computer (Moonraker's agents)
local relayed = nil   -- which worked last: nil (try both), false, true
if AGENT ~= "pushraker" then relayed = true end
local function call(name, params)
    if relayed ~= true then
        local res, err = rpc("server.pushraker." .. name, params)
        if res ~= nil then relayed = false return res end
        if relayed == false then return nil, err end
    end
    local res, err = rpc("server.extensions.request",
        {agent = AGENT, method = name, arguments = params or {}})
    if res ~= nil then relayed = true end
    return res, err
end

local function email_text(v)
    if v then return T("helixscreen.screen.email.on", "On") end
    return T("helixscreen.screen.email.off", "Off")
end

local function on_off(v)
    if v then return T("helixscreen.screen.on", "On") end
    return T("helixscreen.screen.off", "Off")
end

local function has_email()
    for _, d in ipairs((cfg or {}).destinations or {}) do
        if d.type == "email" then return true end
    end
    return false
end

-- Anything but email accounts: without one there is no push to turn on
local function has_push()
    for _, d in ipairs((cfg or {}).destinations or {}) do
        if d.type ~= "email" then return true end
    end
    return not has_email()
end

-- Whether a notification goes anywhere but to email accounts
local function push_on(row)
    if type(row.to) ~= "table" then return row.enabled end
    local other = {}
    for _, d in ipairs((cfg or {}).destinations or {}) do
        other[tostring(d.id)] = d.type ~= "email"
    end
    for _, id in ipairs(row.to) do
        if other[tostring(id)] then return true end
    end
    return false
end

-- ---------- tables ----------

local events = helix.ui.table("events", {
    columns = {{title = T("helixscreen.screen.col.notification", "Notification"), width = 50},
        {title = T("helixscreen.screen.col.push", "Push"), width = 30},
        {title = T("helixscreen.screen.col.email", "Email")}},
    on_activate = function(key) open_event(key) end,
})
local general = helix.ui.table("general", {
    columns = {{title = T("helixscreen.screen.col.setting", "Setting"), width = 46}, {title = ""}},
    on_activate = function(key) open_general(key) end,
})
local options = helix.ui.table("options", {
    columns = {{title = T("helixscreen.screen.col.option", "Option"), width = 70}, {title = ""}},
    on_activate = function(key) pick(key) end,
})

local function push_text(row)
    if not has_push() then return "-" end
    if not push_on(row) then return T("helixscreen.screen.push.off", "Off") end
    if row.priority == "default" then return T("helixscreen.screen.push.on", "On") end
    return T("helixscreen.screen.push.on_priority", "On, {priority}", {priority = priority_name(row.priority)})
end

local function group_label(g)
    if GROUP_LABELS[g] then return GROUP_LABELS[g] end
    g = tostring(g or "")
    return g:sub(1, 1):upper() .. g:sub(2)
end

local function fill_events()
    local rows = {}
    if cfg then
        local meta = cfg.meta or {}
        local email = has_email()
        local group = nil
        for _, r in ipairs(meta.rows or {}) do
            local row = (cfg.rows or {})[r.id]
            local shown = r.available and not r.hidden and row
                and not (r.group == "spoolman" and not meta.spoolman)
            if shown then
                local g = FILAMENT_GROUPS[r.group] and "filaments" or r.group
                if g ~= group then
                    group = g
                    -- A heading row; a tap on it does nothing
                    if g and g ~= "" then
                        rows[#rows + 1] = {key = "group:" .. g, "- " .. group_label(g) .. " -", "", ""}
                    end
                end
                rows[#rows + 1] = {key = r.id, r.label or r.id, push_text(row),
                    email and email_text(row.email) or "-"}
            end
        end
    end
    events:set_rows(rows)
end

local function dest_text(d)
    -- (one that is off never counts as ready)
    if d.enabled == false then return on_off(false) end
    if not d.ready then return T("helixscreen.screen.not_set_up", "Not set up") end
    return T("helixscreen.screen.set_up", "Set up")
end

local function fill_general()
    local rows = {}
    if cfg then
        rows[#rows + 1] = {key = "enabled", T("helixscreen.screen.notifications", "Notifications"), on_off(cfg.enabled)}
        for _, d in ipairs(cfg.destinations or {}) do
            rows[#rows + 1] = {key = "dest:" .. tostring(d.id), tostring(d.name or d.id), dest_text(d)}
        end
        if #(cfg.destinations or {}) == 0 then
            rows[#rows + 1] = {key = "nodest", T("helixscreen.screen.destinations", "Destinations"), T("helixscreen.screen.none_yet", "None yet")}
        end
        rows[#rows + 1] = {key = "test", T("helixscreen.screen.test", "Send a test notification"),
            T("helixscreen.screen.test.tap", "Tap to send")}
    end
    general:set_rows(rows)
end

local function tile_text()
    if not cfg then return "-" end
    if not cfg.enabled then return T("helixscreen.screen.tile.off", "Off") end
    local summary = (cfg.meta or {}).summary
    if type(summary) == "string" and summary ~= "" then return summary end
    return T("helixscreen.screen.tile.on", "On")
end

local function fill()
    fill_events()
    fill_general()
    s_tile:set(tile_text())
end

-- ---------- loading ----------

local function load()
    local c, err = call("get_config")
    if c == nil then
        s_status:set(T("helixscreen.screen.did_not_answer", "pushraker did not answer: {why}", {why = err}))
        s_tile:set("-")
        return false
    end
    cfg = c
    fill()
    s_status:set(T("helixscreen.screen.tap_row", "Tap a row to change it."))
    return true
end

-- ---------- saving ----------

-- A new state from a POST: pushraker's config view (it answers with the
-- whole view).
local function save(method, params, after)
    if saving then
        helix.ui.toast(T("helixscreen.screen.still_saving", "Still saving the last change"), "warning")
        return
    end
    saving = true
    s_status:set(T("helixscreen.screen.saving", "Saving..."))
    local res, err = call(method, params)
    saving = false
    if res == nil then
        s_status:set(T("helixscreen.screen.not_saved", "Not saved"))
        helix.ui.toast(T("helixscreen.screen.not_saved.why", "Not saved: {why}", {why = err}), "error")
        return
    end
    after(res)
    fill()
    s_status:set(T("helixscreen.screen.saved.status", "Saved."))
    local notes = type(res.notes) == "table" and res.notes or {}
    if type(notes[1]) == "string" and notes[1] ~= "" then
        helix.ui.toast(notes[1], "info")
    else
        helix.ui.toast(T("helixscreen.screen.saved", "Saved"), "success")
    end
end

local function save_config(data)
    save("post_config", data, function(res) cfg = res end)
end

-- ---------- the options overlay ----------

local function open_chooser(c)
    choosing = c
    s_choose_title:set(c.title)
    s_choose_text:set(c.text or T("helixscreen.screen.pick", "Pick an option."))
    local rows = {}
    for _, o in ipairs(c.options) do
        rows[#rows + 1] = {key = o[1], o[2], o[1] == c.current and T("helixscreen.screen.current", "current") or ""}
    end
    options:set_rows(rows)
    if not (chooser and chooser.is_open()) then
        chooser = helix.ui.overlay("pushraker__choose", {
            on_close = function() chooser = nil end,
        })
    end
end

function pick(key)
    local c = choosing
    if chooser then chooser.close() end
    choosing = nil
    if not c or key == c.current then return end
    c.apply(key)
end

local function on_off_options() return {{"on", on_off(true)}, {"off", on_off(false)}} end

function open_event(id)
    if not cfg or id:sub(1, 6) == "group:" then return end
    local row = (cfg.rows or {})[id]
    if not row then return end
    local label = id
    for _, r in ipairs((cfg.meta or {}).rows or {}) do
        if r.id == id then label = r.label or id end
    end
    local opts = {}
    if has_push() then
        opts[1] = {"off", T("helixscreen.screen.push.option.off", "Push off")}
        for _, p in ipairs(PRIORITIES) do
            opts[#opts + 1] = {"p:" .. p, T("helixscreen.screen.push.option.on", "Push on, {priority} priority", {priority = priority_name(p)})}
        end
    end
    local email = has_email()
    if email then
        opts[#opts + 1] = {"email:on", T("helixscreen.screen.email.option.on", "Email on")}
        opts[#opts + 1] = {"email:off", T("helixscreen.screen.email.option.off", "Email off")}
    end
    local current = push_on(row) and ("p:" .. tostring(row.priority)) or "off"
    open_chooser({
        title = label,
        text = email and T("helixscreen.screen.now.email", "Push now: {push}. Email: {email}. Priority: how loud a push destination delivers it (min and low arrive silently).", {push = push_text(row), email = email_text(row.email)})
            or T("helixscreen.screen.now", "Push now: {push}. Priority: how loud a push destination delivers it (min and low arrive silently).", {push = push_text(row)}),
        options = opts,
        current = current,
        apply = function(key)
            local patch
            if key == "off" then
                patch = {enabled = false}
            elseif key == "email:on" or key == "email:off" then
                if (key == "email:on") == (row.email == true) then return end
                patch = {email = key == "email:on"}
            else
                patch = {enabled = true, priority = key:sub(3)}
            end
            save_config({rows = {[id] = patch}})
        end,
    })
end

local function send_test()
    if saving then
        helix.ui.toast(T("helixscreen.screen.still_saving", "Still saving the last change"), "warning")
        return
    end
    saving = true
    s_status:set(T("helixscreen.screen.test.sending", "Sending a test notification..."))
    local res, err = call("test")
    saving = false
    if res == nil then
        s_status:set(T("helixscreen.screen.test.not_sent", "Test not sent"))
        helix.ui.toast(T("helixscreen.screen.test.not_sent.why", "Test not sent: {why}", {why = err}), "error")
        return
    end
    local lines = type(res.lines) == "table" and res.lines or {}
    local last = lines[#lines]
    s_status:set(type(last) == "string" and last or T("helixscreen.screen.test.done.status", "Test done."))
    helix.ui.toast(type(last) == "string" and last or T("helixscreen.screen.test.done", "Test done"),
        res.ok and "success" or "warning")
end

function open_general(key)
    if not cfg then return end
    if key == "enabled" then
        open_chooser({
            title = T("helixscreen.screen.enabled.title", "Notifications"),
            text = T("helixscreen.screen.enabled.text", "Off: pushraker sends nothing at all. The settings stay."),
            options = on_off_options(),
            current = cfg.enabled and "on" or "off",
            apply = function(v) save_config({enabled = v == "on"}) end,
        })
    elseif key:sub(1, 5) == "dest:" then
        local id = key:sub(6)
        local d = nil
        for _, x in ipairs(cfg.destinations or {}) do
            if tostring(x.id) == id then d = x end
        end
        if not d then return end
        if d.enabled ~= false and not d.ready then
            helix.ui.toast(T("helixscreen.screen.dest.set_up", "Set up {destination} on the web settings page", {destination = d.name or T("helixscreen.screen.dest.this", "this destination")}), "info")
            return
        end
        if d.enabled ~= false then
            helix.ui.toast(T("helixscreen.screen.dest.text", "Its address and credentials are set on the web settings page."), "info")
            return
        end
        open_chooser({
            title = tostring(d.name or id),
            text = T("helixscreen.screen.dest.text", "Its address and credentials are set on the web settings page."),
            options = on_off_options(),
            current = "off",
            apply = function(v)
                -- Every destination goes back as it is, this one switched
                local list = {}
                for _, x in ipairs(cfg.destinations or {}) do
                    local copy = {}
                    for k, val in pairs(x) do copy[k] = val end
                    if tostring(x.id) == id then copy.enabled = v == "on" end
                    list[#list + 1] = copy
                end
                save_config({destinations = list})
            end,
        })
    elseif key == "nodest" then
        helix.ui.toast(T("helixscreen.screen.dest.add", "Add a destination on the web settings page"), "info")
    elseif key == "test" then
        helix.ui.confirm(T("helixscreen.screen.test.ask", "Send a test notification?"),
            T("helixscreen.screen.test.ask.text", "pushraker sends one to every destination that is set up, with a camera picture if it has one."), {
            confirm_text = T("helixscreen.screen.test.send", "Send"),
            on_confirm = function() send_test() end,
        })
    end
end

-- ---------- entry points ----------

local function open_page()
    if page and page.is_open() then return end
    page = helix.ui.overlay("pushraker__page", {
        on_close = function() page = nil end,
    })
    s_status:set(T("helixscreen.screen.reading", "Reading the settings..."))
    load()
end

helix.ui.on("open", function() open_page() end)
helix.ui.on("refresh", function()
    s_status:set(T("helixscreen.screen.reading", "Reading the settings..."))
    load()
end)
for i, name in ipairs({"tab_events", "tab_general"}) do
    helix.ui.on(name, function() s_tab:set(i - 1) end)
end

-- The tile's line: read once Moonraker is likely up, then again now and then
-- (a change on the web page shows here too).
local tile_retry = false
local function tile_refresh()
    if page and page.is_open() then return end
    if not load() and not tile_retry then
        tile_retry = true
        helix.timer.after(60 * 1000, function()
            tile_retry = false
            tile_refresh()
        end)
    end
end
helix.timer.after(5 * 1000, tile_refresh)
helix.timer.every(15 * 60 * 1000, tile_refresh)
