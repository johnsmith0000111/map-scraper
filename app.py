from flask import Flask, render_template_string, request, send_file
from flask_socketio import SocketIO
import asyncio
import threading
from playwright.async_api import async_playwright
import pandas as pd

app = Flask(__name__)
# SocketIO setup with robust settings
socketio = SocketIO(app, async_mode='threading', cors_allowed_origins="*")

HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>G-Maps Deep Scraper v5.1</title>
    <script src="https://cdn.tailwindcss.com"></script>
    <script src="https://cdnjs.cloudflare.com/ajax/libs/socket.io/4.0.1/socket.io.js"></script>
</head>
<body class="bg-slate-950 text-slate-100 min-h-screen p-10 font-sans">
    <div class="max-w-3xl mx-auto bg-slate-900 border border-slate-800 rounded-3xl shadow-2xl overflow-hidden">
        <div class="p-8 bg-indigo-700 text-center font-bold text-2xl">
            🛡️ GOOGLE MAPS UNIQUE SCRAPER (FIXED)
        </div>

        <div id="form-container" class="p-8 space-y-6">
            <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
                <input id="cat" type="text" placeholder="Category (e.g. Gym)" class="bg-slate-800 p-4 rounded-xl outline-none border border-slate-700 focus:border-indigo-500">
                <input id="city" type="text" placeholder="City, State" class="bg-slate-800 p-4 rounded-xl outline-none border border-slate-700 focus:border-indigo-500">
            </div>
            <button onclick="startMission()" class="w-full bg-indigo-600 hover:bg-indigo-700 py-4 rounded-xl font-bold shadow-lg transition transform active:scale-95">Start Extraction</button>
        </div>

        <div id="status-container" class="hidden p-8 border-t border-slate-800">
            <div class="flex justify-between mb-4">
                <h2 id="stats" class="text-2xl font-bold text-indigo-400 font-mono">0 Unique Shops</h2>
                <div id="spinner" class="animate-spin h-6 w-6 border-4 border-indigo-500 border-t-transparent rounded-full"></div>
            </div>
            <div id="console" class="bg-black rounded-xl p-4 h-80 overflow-y-auto font-mono text-xs text-green-500 border border-slate-700">
                > System Booting...
            </div>
            <div id="action-area" class="hidden mt-6">
                <a href="/download" class="block w-full bg-green-600 text-center py-4 rounded-xl font-bold shadow-xl">📥 DOWNLOAD DATA (CSV)</a>
            </div>
        </div>
    </div>

    <script>
        var socket = io();
        function startMission() {
            const cat = document.getElementById('cat').value;
            const city = document.getElementById('city').value;
            if(!cat || !city) return alert("Fill all fields");
            document.getElementById('form-container').classList.add('hidden');
            document.getElementById('status-container').classList.remove('hidden');
            socket.emit('launch', {cat, city});
        }
        socket.on('log', function(data) {
            const consoleDiv = document.getElementById('console');
            consoleDiv.innerHTML += `<br><span class="text-gray-500">[${new Date().toLocaleTimeString()}]</span> ${data.msg}`;
            consoleDiv.scrollTop = consoleDiv.scrollHeight;
            if(data.count !== undefined) document.getElementById('stats').innerText = data.count + " Unique Shops";
        });
        socket.on('done', () => {
            document.getElementById('spinner').classList.add('hidden');
            document.getElementById('action-area').classList.remove('hidden');
        });
    </script>
</body>
</html>
"""

async def run_scraper(cat, city, sid):
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        # Stealthy context
        context = await browser.new_context(user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36")
        page = await context.new_page()

        query = f"{cat} in {city}"
        socketio.emit('log', {'msg': f'Target Found: {query}'}, to=sid)
        
        await page.goto(f"https://www.google.com/maps/search/{query.replace(' ', '+')}")
        
        try:
            await page.wait_for_selector('div[role="feed"]', timeout=15000)
        except:
            socketio.emit('log', {'msg': 'Error: Google Maps feed not loading.'}, to=sid)
            await browser.close()
            return

        # --- UNIQUE LINK COLLECTION ---
        unique_links = set()
        socketio.emit('log', {'msg': 'Deep scanning for unique entries...'}, to=sid)
        
        attempts = 0
        while attempts < 30: # Higher scroll limit for more data
            # FIXED JAVASCRIPT CALL (No f-strings for JS to avoid syntax error)
            await page.evaluate('''() => {
                const feed = document.querySelector('div[role="feed"]');
                if (feed) feed.scrollBy(0, 10000);
            }''')
            
            await page.wait_for_timeout(3000)
            
            # Find all shop links
            shop_elements = await page.query_selector_all('a.hfpxzc')
            new_found = 0
            for el in shop_elements:
                link = await el.get_attribute('href')
                if link and link not in unique_links:
                    unique_links.add(link)
                    new_found += 1
            
            socketio.emit('log', {'msg': f'Scanned Batch: {len(unique_links)} unique items found.', 'count': len(unique_links)}, to=sid)
            
            if new_found == 0:
                attempts += 1
            else:
                attempts = 0 # Reset attempts if we keep finding new stuff
                
            if "You've reached the end of the list" in await page.content():
                break

        # --- DATA EXTRACTION ---
        results = []
        links_list = list(unique_links)
        socketio.emit('log', {'msg': f'Final count: {len(links_list)}. Starting clean extraction...'}, to=sid)
        
        for i, link in enumerate(links_list):
            try:
                await page.goto(link)
                await page.wait_for_timeout(3500) # Wait for panel to load

                name = await page.locator('h1.DUwDvf').first.inner_text() if await page.locator('h1.DUwDvf').count() > 0 else "N/A"
                phone = "N/A"
                p_btn = page.locator('button[data-item-id^="phone:tel:"]')
                if await p_btn.count() > 0: phone = await p_btn.first.inner_text()

                addr = "N/A"
                a_btn = page.locator('button[data-item-id="address"]')
                if await a_btn.count() > 0: addr = await a_btn.first.inner_text()

                results.append({"Name": name, "Phone": phone, "Address": addr})
                socketio.emit('log', {'msg': f'[{i+1}/{len(links_list)}] Extracted: {name}'}, to=sid)
            except:
                continue

        # Save unique data
        if results:
            pd.DataFrame(results).drop_duplicates().to_csv("master_leads.csv", index=False)
        
        await browser.close()
        socketio.emit('done', to=sid)

@app.route('/')
def index(): return render_template_string(HTML_TEMPLATE)

@socketio.on('launch')
def handle_launch(data):
    sid = request.sid
    # Optimized threading for Python 3.14
    def start_loop():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(run_scraper(data['cat'], data['city'], sid))
        finally:
            loop.close()
            
    threading.Thread(target=start_loop, daemon=True).start()

@app.route('/download')
def download(): return send_file("master_leads.csv", as_attachment=True)

if __name__ == '__main__':
    socketio.run(app, port=5000)
