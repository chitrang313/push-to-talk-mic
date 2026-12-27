# every model on the same sentences, with the settings of the app. measure.py FOLDER_WITH_MODELS
import re,subprocess,sys,time,wave,os
from pathlib import Path
sys.path[:0]=["app","app/tests"]
import speech; from bench import wrong_words,words,quiet_in_noise
SAY={"en_IN":["Please open the settings page and add a button for dark mode.","Send the report to my manager before lunch, and tell him the build is ready.",
 "I want to test the microphone with a longer sentence, because short ones are too easy for every model.","Check why the login screen crashes when the internet is slow."],
"en_US":["Write a function that sorts the list by date and removes the duplicates.","Yes, go on."],
"hi_IN":["मुझे कल सुबह सात बजे का अलार्म लगाना है और मीटिंग का समय भी बताओ","सेटिंग पेज खोलो","मैं एक छोटा माइक बना रहा हूँ। जब मैं बटन दबाता हूँ तो वह मेरी आवाज़ रिकॉर्ड करता है।",
 "इस फाइल में जो गलती है उसे ठीक करो और मुझे बताओ कि क्या बदला","आज शाम को बारिश होगी क्या, मुझे बाजार जाना है"]}
voices=subprocess.run(["say","-v","?"],capture_output=True,text=True).stdout
tests=[]
for lang,texts in SAY.items():
    v=[re.sub(r"\s+"+lang+".*","",l) for l in voices.splitlines() if " "+lang in l]; v=[x for x in v if x in("Samantha","Rishi","Lekha")] or v[:1]; print(lang,v)
    for i,t in enumerate(texts):
        f=f"{lang}{i}.wav"; subprocess.run(["say","-v",v[0],"-o",f,"--file-format=WAVE","--data-format=LEI16@16000",t],check=True)
        with wave.open(f) as w: tests.append((lang,t,w.readframes(w.getnframes())))
for lang in SAY: print(lang,"words",sum(len(words(t)) for l,t,_ in tests if l==lang),"seconds",[round(len(s)/32000,1) for l,_,s in tests if l==lang])
for model in sorted(Path(sys.argv[1]).glob("*.bin"),key=lambda p:p.stat().st_size):
    log=f"{model.stem}.log"; os.environ["PTT_WHISPER_LOG"]=log
    e=speech.WhisperServer(Path("app/engine/whisper-server"),model); t=time.time(); e.start(); e.text(bytes(64000),"en"); print(f"\n== {model.name} {model.stat().st_size/2**20:.0f} MB, loaded in {time.time()-t:.1f} s",flush=True)
    for lang in SAY:
        wrong=noisy=0; took=[]
        for l,said,sound in tests:
            if l!=lang: continue
            t=time.time(); h=" ".join(e.text(sound,"auto").split()); took.append(time.time()-t); w=wrong_words(said,h); wrong+=w
            n=" ".join(e.text(quiet_in_noise(sound),"auto").split()); noisy+=wrong_words(said,n)
            if w: print("     ",w,h,flush=True)
        print(f"   {lang}: {wrong} wrong, in noise {noisy} wrong, {sum(took)/len(took):.1f} s each",flush=True)
    rss=subprocess.run(["ps","-o","rss=","-p",str(e.process.pid)],capture_output=True,text=True).stdout.strip(); e.stop()
    text=open(log,errors="replace").read(); parts=re.findall(r"(?:kv \w+ size|compute buffer \(\w+\)|model size|Metal total size|\w+ total size)\s*=\s*[\d.]+ MB",text)
    print("   memory:",int(rss)//1024,"MB in use;",sorted(set(parts)))
