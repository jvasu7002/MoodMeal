"""Same-origin public pages. Never collect a Firebase password on the API."""
import os
import re
from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse, Response

router = APIRouter()
CONTACT = "vasuj0814@gmail.com"


def page(title, content):
    return HTMLResponse(f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} | MoodMeal</title><link rel="stylesheet" href="/account.css">
<main><header>MoodMeal · Vasu Jain</header><h1>{title}</h1>{content}
<hr><p>Need help? Email <a href="mailto:{CONTACT}">{CONTACT}</a>.
Never email passwords or verification codes.</p>
<nav><a href="/privacy">Privacy Policy</a> · <a href="/delete-account">Delete account</a></nav>
</main></html>""")


@router.get("/account.css", include_in_schema=False)
def stylesheet():
    return Response("""
body{background:#fff5e7;color:#452316;font:1.05rem/1.6 system-ui;margin:0}
main{max-width:40rem;margin:3vh auto;padding:clamp(1rem,5vw,3rem);background:white;border-radius:24px}
header,h2,a{color:#983408}header{font-weight:800}h1,h2{line-height:1.2}
input:not([type=checkbox]),button{display:block;font:inherit;width:100%;padding:.72rem;box-sizing:border-box;margin:.4rem 0 1rem;border:1px solid #995429;border-radius:12px}
button{background:#94231a;color:white;font-weight:bold;cursor:pointer}button:disabled{opacity:.65}
hr{border:0;border-top:1px solid #ffd099;margin-top:2rem}a{overflow-wrap:anywhere}
""", media_type="text/css")


@router.get("/privacy", include_in_schema=False)
def privacy():
    return page("Privacy Policy", """
<p>Effective 23 December 2026. MoodMeal suggests food and helps you discover restaurants.
It does not take orders or arrange delivery.</p>
<h2>Accounts and saved information</h2>
<p>Google Firebase Authentication manages your email, password credentials and account ID.
Cloud Firestore stores your profile, including your name, email, dietary preferences, cuisines,
budget, companions and preferred distance. Saved restaurants include their coordinates, city
and distance. Your device may cache these records. Theme preferences and campaign configuration
are stored locally.</p>
<h2>Location and voice</h2>
<p>When Home loads or you request nearby places, MoodMeal may use foreground approximate or
precise location. You can decline and enter an area manually. Device geocoding services,
OpenStreetMap Nominatim, Overpass providers and our Render-hosted API process coordinates
or place names for search and distance calculations. Opening directions passes the destination
to Maps. Optional microphone dictation and read-aloud features use device speech services,
which may process audio or text online under the provider’s policies.</p>
<h2>AI and reports</h2>
<p>Our API processes your questions, mood, preferences, budget and optional location.
Google Gemini receives prompts and relevant food preferences to generate ideas.
Avoid adding sensitive personal information. Automated filters can make mistakes.
Report Response sends the selected answer and reason with your account identifier
for developer review. Reports are not public. Sharing a card sends it to the app you choose.</p>
<h2>Protection and retention</h2>
<p>Network requests use HTTPS. We do not sell personal information. We keep account data
and favorites until removal or account deletion. Reports are kept until removed by
reviewers or account deletion. AI text is not saved as chat history in our account database.
Older versions put inputs in request URLs. Hosting, AI, speech and mapping providers may retain
operational logs under their own policies and process data outside your country.
Deleting your account does not erase copies you shared with others or independent provider logs.</p>
<h2>Your choices</h2>
<p>Edit your profile, remove favorites, revoke permissions in Android Settings, or
<a href="/delete-account">delete your account</a>. Completed deletions leave a temporary
account-ID marker for at least two hours to prevent stale access. Pending requests are
retained until resolved. Contact us below with privacy questions or requests.</p>
""")


@router.get("/delete-account", include_in_schema=False)
def deletion_page():
    return page("Delete your MoodMeal account", """
<p>Sign in again to permanently remove your Firebase login, profile, saved restaurants,
reports and other account records. This cannot be undone. A temporary ID marker blocks
stale access. See our privacy policy for retention details.</p>
<p>Your password goes directly to Google Firebase. You can also use Settings → Delete Account
in the updated app, or email the address below from your registered email to request help.
We must verify ownership before deletion.</p>
<form id="remove" method="post">
<label>Email<input type="email" id="email" autocomplete="username" required></label>
<label>Password<input id="password" type="password" autocomplete="current-password" required></label>
<label><input type="checkbox" required> I understand deletion is permanent.</label>
<button disabled>Delete my account permanently</button></form>
<p id="status" role="status" aria-live="polite"></p>
<noscript>Enable JavaScript or request deletion by email below.</noscript>
<script src="/delete.js" defer></script>""")


@router.get("/account/web-config", include_in_schema=False)
def public_config():
    # Restricted Firebase Web client identifier only. No Admin or service keys.
    key = os.getenv("MOODMEAL_FIREBASE_WEB_KEY")
    # Fail closed on an accidentally pasted service account, file path or token.
    # Format alone cannot establish project, restrictions or key ownership.
    if not key or not re.fullmatch(r"AIza[A-Za-z0-9_-]{35}", key):
        raise HTTPException(503, "Web sign-in unavailable.")
    return {"apiKey": key}


@router.get("/delete.js", include_in_schema=False)
def deletion_script():
    return Response("""
const form=document.querySelector('#remove'), button=form.querySelector('button');
const statusLine=document.querySelector('#status');
button.disabled=false;
form.onsubmit=async (event)=>{
  event.preventDefault();
  button.disabled=true;
  statusLine.textContent='Verifying your sign-in…';
  try {
    const cfg=await fetch('/account/web-config',{signal:AbortSignal.timeout(10000)});
    if(!cfg.ok) throw Error();
    const key=(await cfg.json()).apiKey;
    const auth=await fetch('https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key='+encodeURIComponent(key),{
      method:'POST',referrerPolicy:'origin',headers:{'Content-Type':'application/json'},signal:AbortSignal.timeout(20000),
      body:JSON.stringify({email:form.querySelector('#email').value.trim(),
        password:form.querySelector('#password').value,returnSecureToken:true})
    });
    form.reset();
    if(!auth.ok) throw Error();
    const session=await auth.json();
    if(!session.idToken) throw Error();
    statusLine.textContent='Removing account data…';
    const result=await fetch('/account/delete',{method:'POST',signal:AbortSignal.timeout(60000),
      headers:{'Content-Type':'application/json','Authorization':'Bearer '+session.idToken},
      body:JSON.stringify({confirm:'DELETE'})});
    if(!result.ok || !(await result.json()).deleted) throw Error();
    form.hidden=true;
    statusLine.textContent='Your MoodMeal account has been deleted.';
  } catch {
    form.reset();
    statusLine.textContent='Deletion could not be confirmed. Check your sign-in, retry or contact support below.';
    button.disabled=false;
  }
};
""", media_type="application/javascript")
