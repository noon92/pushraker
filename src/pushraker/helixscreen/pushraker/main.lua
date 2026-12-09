-- SPDX-License-Identifier: GPL-3.0-or-later
-- SPDX-PackageHomePage: https://github.com/noon92/pushraker
--
-- pushraker on the printer screen (HelixScreen): its settings, as the page
-- "Notifications" and a home tile.
--
-- Two tabs, each a list where a tap opens the setting's options; picking
-- one saves it right away:
--
--   Notifications  every notification this printer can send (print
--                  started, paused, complete, errors, ...), in the web
--                  page's groups: off, or on with a priority, and e-mail
--                  on or off when e-mail is set up. The list is whatever
--                  server.pushraker.get_config says (meta.rows), so
--                  notifications added in later releases show up here
--                  without a change to this plugin. Saved with
--                  server.pushraker.post_config, which merges a partial
--                  update ({rows = {<id> = {enabled, priority, email}}})
--                  over the stored settings.
--   General        notifications on or off as a whole, the push service,
--                  e-mail and webhook on or off, and a test send
--                  (server.pushraker.test).
--
-- What needs typing (the service and its credentials, message templates,
-- custom notifications) stays on the web settings page.

local PRIORITIES = {"min", "low", "default", "high", "max"}
local PROVIDERS = {
    ntfy = "ntfy", gotify = "Gotify", pushover = "Pushover",
    telegram = "Telegram", discord = "Discord", discord_dm = "Discord (direct message)",
}
-- The web page's group names; a group not listed here shows its own name
local GROUP_LABELS = {
    print = "Print", fault = "Faults", chamber = "Chamber temperature",
    filaments = "Filaments",
}
-- Spoolman's rows and the backup spools' rows: one group, as on the web page
local FILAMENT_GROUPS = {spoolman = true, refill = true, filament = true}
local WEB_HINT = "Services, messages and custom notifications: pushraker's web settings page."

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
    if res == nil then return nil, tostring(err or "no answer") end
    return unwrap(res)
end

local function on_off(v) return v and "On" or "Off" end

-- ---------- tables ----------

local events = helix.ui.table("events", {
    columns = {{title = "Notification", width = 50}, {title = "Push", width = 30}, {title = "E-mail"}},
    on_activate = function(key) open_event(key) end,
})
local general = helix.ui.table("general", {
    columns = {{title = "Setting", width = 46}, {title = ""}},
    on_activate = function(key) open_general(key) end,
})
local options = helix.ui.table("options", {
    columns = {{title = "Option", width = 70}, {title = ""}},
    on_activate = function(key) pick(key) end,
})

local function push_text(row)
    if not row.enabled then return "Off" end
    if row.priority == "default" then return "On" end
    return "On, " .. tostring(row.priority)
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
        local email = cfg.email_enabled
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
                    email and on_off(row.email) or "-"}
            end
        end
    end
    events:set_rows(rows)
end

local function provider_text()
    local name = PROVIDERS[cfg.provider]
    if not name or name == "" then return "Not set up" end
    return name .. (cfg.push_enabled and "" or " (off)")
end

local function fill_general()
    local rows = {}
    if cfg then
        rows[#rows + 1] = {key = "enabled", "Notifications", on_off(cfg.enabled)}
        rows[#rows + 1] = {key = "push", "Push service", provider_text()}
        rows[#rows + 1] = {key = "email", "E-mail", on_off(cfg.email_enabled)}
        rows[#rows + 1] = {key = "webhook", "Webhook", on_off(cfg.webhook_enabled)}
        rows[#rows + 1] = {key = "test", "Send a test notification", "Tap to send"}
    end
    general:set_rows(rows)
end

local function tile_text()
    if not cfg then return "-" end
    if not cfg.enabled then return "Off" end
    local summary = (cfg.meta or {}).summary
    if type(summary) == "string" and summary ~= "" then return summary end
    return "On"
end

local function fill()
    fill_events()
    fill_general()
    s_tile:set(tile_text())
end

-- ---------- loading ----------

local function load()
    local c, err = rpc("server.pushraker.get_config")
    if c == nil then
        s_status:set("pushraker did not answer: " .. err)
        s_tile:set("-")
        return false
    end
    cfg = c
    fill()
    s_status:set("Tap a row to change it.")
    return true
end

-- ---------- saving ----------

-- A new state from a POST: pushraker's config view (it answers with the
-- whole view).
local function save(method, params, after)
    if saving then
        helix.ui.toast("Still saving the last change", "warning")
        return
    end
    saving = true
    s_status:set("Saving...")
    local res, err = rpc(method, params)
    saving = false
    if res == nil then
        s_status:set("Not saved")
        helix.ui.toast("Not saved: " .. err, "error")
        return
    end
    after(res)
    fill()
    s_status:set("Saved.")
    local notes = type(res.notes) == "table" and res.notes or {}
    if type(notes[1]) == "string" and notes[1] ~= "" then
        helix.ui.toast(notes[1], "info")
    else
        helix.ui.toast("Saved", "success")
    end
end

local function save_config(data)
    save("server.pushraker.post_config", data, function(res) cfg = res end)
end

-- ---------- the options overlay ----------

local function open_chooser(c)
    choosing = c
    s_choose_title:set(c.title)
    s_choose_text:set(c.text or "Pick an option.")
    local rows = {}
    for _, o in ipairs(c.options) do
        rows[#rows + 1] = {key = o[1], o[2], o[1] == c.current and "current" or ""}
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

local function on_off_options() return {{"on", "On"}, {"off", "Off"}} end

function open_event(id)
    if not cfg or id:sub(1, 6) == "group:" then return end
    local row = (cfg.rows or {})[id]
    if not row then return end
    local label = id
    for _, r in ipairs((cfg.meta or {}).rows or {}) do
        if r.id == id then label = r.label or id end
    end
    local opts = {{"off", "Push off"}}
    for _, p in ipairs(PRIORITIES) do
        opts[#opts + 1] = {"p:" .. p, "Push on, " .. p .. " priority"}
    end
    local email = cfg.email_enabled
    if email then
        opts[#opts + 1] = {"email:on", "E-mail on"}
        opts[#opts + 1] = {"email:off", "E-mail off"}
    end
    local current = row.enabled and ("p:" .. tostring(row.priority)) or "off"
    open_chooser({
        title = label,
        text = "Push now: " .. push_text(row)
            .. (email and (". E-mail: " .. on_off(row.email)) or "")
            .. ". Priority: how loud the push service delivers it (min and low arrive silently).",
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
        helix.ui.toast("Still saving the last change", "warning")
        return
    end
    saving = true
    s_status:set("Sending a test notification...")
    local res, err = rpc("server.pushraker.test")
    saving = false
    if res == nil then
        s_status:set("Test not sent")
        helix.ui.toast("Test not sent: " .. err, "error")
        return
    end
    local lines = type(res.lines) == "table" and res.lines or {}
    local last = lines[#lines]
    s_status:set(type(last) == "string" and last or "Test done.")
    helix.ui.toast(type(last) == "string" and last or "Test done",
        res.ok and "success" or "warning")
end

function open_general(key)
    if not cfg then return end
    if key == "enabled" then
        open_chooser({
            title = "Notifications",
            text = "Off: pushraker sends nothing at all. The settings stay.",
            options = on_off_options(),
            current = cfg.enabled and "on" or "off",
            apply = function(v) save_config({enabled = v == "on"}) end,
        })
    elseif key == "push" then
        if not PROVIDERS[cfg.provider] then
            helix.ui.toast("Set up a push service on the web settings page", "info")
            return
        end
        open_chooser({
            title = "Push service: " .. PROVIDERS[cfg.provider],
            text = "The service, its address and its credentials are set on the web settings page.",
            options = on_off_options(),
            current = cfg.push_enabled and "on" or "off",
            apply = function(v) save_config({push_enabled = v == "on"}) end,
        })
    elseif key == "email" or key == "webhook" then
        local field = key .. "_enabled"
        open_chooser({
            title = key == "email" and "E-mail" or "Webhook",
            text = "Set up its server and address on the web settings page first; pushraker refuses to turn it on without them.",
            options = on_off_options(),
            current = cfg[field] and "on" or "off",
            apply = function(v) save_config({[field] = v == "on"}) end,
        })
    elseif key == "test" then
        helix.ui.confirm("Send a test notification?",
            "pushraker sends one to every service that is on, with a camera snapshot if it has one.", {
            confirm_text = "Send",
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
    s_status:set("Reading the settings...")
    load()
end

helix.ui.on("open", function() open_page() end)
helix.ui.on("refresh", function()
    s_status:set("Reading the settings...")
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
