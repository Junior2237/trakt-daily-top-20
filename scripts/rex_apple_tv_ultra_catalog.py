"""Independent Apple TV titled-artwork catalog; never edits textless artwork."""
import os,re,json,time,base64,subprocess,unicodedata,concurrent.futures,math,threading,copy
from datetime import datetime,timezone
from urllib.parse import urlparse,urljoin
import requests,cv2,numpy as np
from difflib import SequenceMatcher
TMDB="https://api.themoviedb.org/3"
PROD="https://raw.githubusercontent.com/Junior2237/rex-poster-test/refs/heads/main/"
API="https://api.github.com/repos/Junior2237/rex-poster-test"
FILE="apple_tv_ultra_landscapes.json"
# User-requested exclusions scoped to the Apple TV titled poster feed.
EXCLUDED_TITLES={
    "tv:63174",  # Lucifer
    "movie:16871",  # Drag Me to Hell
    "movie:8413",  # Event Horizon
    "movie:713704",  # Evil Dead Rise
    "movie:1461254",  # Salmokji: Whispering Water
    "movie:11906",  # Suspiria
    "movie:764",  # The Evil Dead
    "movie:807172",  # The Exorcist: Believer
}

def eligible_chart_rows(rows):
    return [row for row in rows if f"{row['media_type']}:{row['id']}" not in EXCLUDED_TITLES]

SAFE_ZONE=(.06,.08,.94,.64)
QUALITY_VERSION=5
MIN_W,MIN_H,MIN_DETAIL=3840,2160,750
MIN_FINE_DETAIL=0.95
MIN_DETAIL_COVERAGE=0.25
SCAN_PAGES=160
STANDARD_CANDIDATES=48
DEEP_CANDIDATES=120
AUDIT_BATCH_SIZE=72
AUDIT_WORKERS=12
DEEP_BATCH_SLOTS=18
# Overlap provider I/O without launching more CPU-heavy OCR than the runner can handle.
OCR_SLOTS=threading.BoundedSemaphore(max(1,min(8,os.cpu_count() or 4)))

def run_ocr(*args,**kwargs):
    with OCR_SLOTS:
        return subprocess.run(*args,**kwargs)

CHARTS=(("trending-movies","trending/movie/day","movie"),("trending-tv","trending/tv/day","tv"),("popular-movies","movie/popular","movie"),("popular-tv","tv/popular","tv"))
REJECTED_PATHS={"/yNy8KolDIEiBHviy7ovh1Ec8e3e.jpg","/tPWnJ7aKux8Jw13xTq9cRA2by4o.jpg","/hmYRtv9Wgy0bjTS1cQuqUG448kt.jpg","/jZWGMehUzE3JdEBt9aWMP5GXh7A.jpg"}
USER_TITLE_REVIEW={
  "/ryiMqjkrwNyMZ05KxQvOhk9q1rW.jpg": "Resident Evil",
  "/2y6lz7YoGVHa2ZEQkvm47kCIfVZ.jpg": "The Chosen",
  "/c6GuaxqjObdqISSXwTdHAj80Etv.jpg": "South Park",
  "/ietwycQ8e6TVqU854HXPkgbAPeI.jpg": "Family Guy",
  "/xSbCHliGcks410LZuy24BeWcLh6.jpg": "The Simpsons",
  "/koIKSpNpGId6eKSFSeoIcbHdZ32.jpg": "Bleach",
  "/zMVcQIAAAyBgJNEZ4EY2gkd4HCJ.jpg": "Signal",
  "/2tXjk3lEu8eOBuiFTFQqnbSVAJH.jpg": "Stranger Things",
  "/7n8JTVyb6Azo07eFlLbNhuX9tX2.jpg": "The Mentalist",
  "https://static.tvmaze.com/uploads/images/original_untouched/423/1058258.jpg": "The Rookie",
  "/2FEIbHSL9NIDXtDnPzmj2yzCAwO.jpg": "The Rookie",
  "/h761VoXACaHfON8WxZ1D4SASzz7.jpg": "The Office",
  "https://static.tvmaze.com/uploads/images/original_untouched/407/1017810.jpg": "Community",
  "/RB3XlvvYrwRtMfcFVWrVEvpbDe.jpg": "Community",
  "/csmmCptKjARYnGV0bEVcIYYXxBi.jpg": "Supernatural",
  "https://static.tvmaze.com/uploads/images/original_untouched/413/1034786.jpg": "The Bear",
  "/8uS7Gpc7tQjtlK5sQCyl2SPzNos.jpg": "Law & Order: Special Victims Unit",
  "/gf1cTS5rYIgGDMvqjPZaTbD3Ycy.jpg": "Parasite",
  "/8Rb7nzfUuEKgc4yF35aB7NUOBuP.jpg": "Titanic",
  "/2qZCr4aePuDnbA4pBbCMDwbJDsP.jpg": "Bones",
  "/jLKOIo0SXgn6F9WiKmzRMLzlGve.jpg": "Ghosts",
  "/c0Svf0ok0JnyHce3hxpFeYyHXgB.jpg": "FBI",
  "/ogE9h8PzZvpPVNYeCSXHlEZRm8X.jpg": "Rosebush Pruning",
  "/d2dzvrP4H9CzedYTPbpJhkev66A.jpg": "Coco",
  "/fuald0DcDeoL90kvLLuRK7Hb2mV.jpg": "Sinners",
  "/6LdXgqxkzPglVu0fHvcpLompw92.jpg": "Survivor",
  "/vXDOuY7Opnb3h0qKnCN1bTZ2Bfb.jpg": "Get Out",
  "/evMpW6a4CP0ZVV1MXJP5hTmVzOC.jpg": "Joker",
  "/s1VcwpTGeu5p6USUTYtaSCTKISF.jpg": "The West Wing",
  "https://static.tvmaze.com/uploads/images/original_untouched/384/960581.jpg": "Severance",
  "/gXfxRePv8TNlbiioneAzL9QXaW0.jpg": "Emmerdale",
  "/lsJ7Pg49OqX5mGtyIR4OezLYuAr.jpg": "Iron Man 2",
  "/65u00kwFndN5XROJPfd48A9YAWJ.jpg": "Shelter",
  "/bcxwpA9eT6rExkUD8dJWpf7trC3.jpg": "Frozen",
  "/k5DePJL0c8cWwmuUIFXHmqwIgFK.jpg": "Chicago Med",
  "/ppF6t3eKHL0e6ggk3P8LhGav4fC.jpg": "GoodFellas",
  "/ecCdWf2AKIXACu0PgG4KaXEVg0e.jpg": "Young Sheldon",
  "/8BAjrNXtzXlznedNcWODDf3U4bU.jpg": "Send Help",
  "/6HTP8xan3HdBCdUi15SDqjWKAOB.jpg": "Shrinking",
  "/rCtrWOY576kEPLYVcPHXXjL0i0t.jpg": "2001: A Space Odyssey",
  "/btgJvRUzdPtPgqVXwU2rlsDGlTl.jpg": "The Prestige",
  "/z7D92Edbp3hHYd9YrWQqUBxY7eO.jpg": "Is God Is",
  "/2ehYIUJbQMOKXojAcy7wga7vKjw.jpg": "How to Make a Killing",
  "/ltefqrqK6L6un0gy5jyWz7dtxuf.jpg": "Francesca Next Door",
  "/b1TssUuZZ9WwgIxBvY8XUimQ4dB.jpg": "Masterplan",
  "/sNsGvt7xILxjuzIc2vHsrWwvi9V.jpg": "Law & Order Toronto: Criminal Intent",
  "/fKwpqW5DFl9BUCKItodU5ck4pj5.jpg": "Scrubs",
  "/17P1vwKOtR7sPP2W9eDImCl4WPJ.jpg": "Gotham",
  "/6peYEDo1KGiGIVhRle79afp5O21.jpg": "Tangled",
  "/ojmIpLtJOoRlGLpcsLeFdoHbyiH.jpg": "M*A*S*H",
  "/ot2imy34uDkUzAvm3VzCSE9XKjz.jpg": "Lucifer",
  "https://static.tvmaze.com/uploads/images/original_untouched/436/1090002.jpg": "1923",
  "/j4UReAKou3KO0i7wmXVAVgubqtf.jpg": "St. Denis Medical",
  "/5LDTitLE8qTLcyqnjiBMLcvqc1F.jpg": "Yellowstone",
  "/tdhf2onm709zZmiDANSTYVybMON.jpg": "Star Trek",
  "/76qjwzIKVXBTqhkE6gmxWUYTvBp.jpg": "Elf",
  "/fMpyTEVdalxaGItSxQd1ECEzO65.jpg": "MacGyver",
  "/jzbFHvQkuqRLFCXvhgpNpJlWXvr.jpg": "QI",
  "/hRdMCVdj2gvI7OBqoRcakNtM5PG.jpg": "2 Broke Girls",
  "/kuMhUcoFQaTm0bMJrogkRY5nsNZ.jpg": "Exit 8",
  "/cOOYuvwRMnaHSdQOmldnkjLJ0Jq.jpg": "The Marvels",
  "/jKNdT94rJbRjUyYhddGGfypSI73.jpg": "One Flew Over the Cuckoo's Nest",
  "/vObOyIYCWdR1WhvuwxzbnGNWMUX.jpg": "Riverdale",
  "/wjQ6jH6YUijR2Y7OFMTSbZGUUhq.jpg": "Skyfall",
  "/3FuNUcxHzX0bqLrSg3fkCKPAsXK.jpg": "Challengers",
  "/27fB3R2S3obIfjFgoWjcAo2NS8y.jpg": "Sicario",
  "/8G4bHoujP0wHGaMxqPg1m7dJrZu.jpg": "Cinderella",
  "/5Bzmhobfe4OiF0beUOnqhDSll4r.jpg": "The Waltons",
  "/jYuLKepFfuqwnYf1nRRq1sOkYI7.jpg": "The Shield"
}

# Paths reviewed against the full frame and the existing menu-safe crop.
VISUAL_PILOT_REV="visual-title-pilot-v1"
VISUAL_PILOT_JOBS=[["movie:533535","Deadpool & Wolverine","/wNa8cZp4fjF5Fa1oE5HhF6Km7kK.jpg"],("movie:238","The Godfather","/6b7bk6zMwOji2qlecI35sFPw5hE.jpg"),["tv:203687","Bugs Bunny Builders","/fogJrNMYHRRlyBEXJ5JNn7Otikn.jpg"],["tv:201836","The Way Home","/bjD1UloH9usE7tnMVARLX8bFVtb.jpg"],["movie:9799","The Fast and the Furious","/iVpi0RR7wMrsuM5NXC6lzA7Fxab.jpg"],["movie:11667","Street Fighter","/kDJeufyEUsg1w7uFlxTf2uKigiF.jpg"],["movie:653","Nosferatu","/ibliI4dhs3hjmDAYEBqhB4pSA6n.jpg"],["tv:74321","Will & Grace","/s7LxtjukKglXZ1jBf26Bmgwxq27.jpg"],["tv:4454","Will & Grace","/s7LxtjukKglXZ1jBf26Bmgwxq27.jpg"],["tv:19614","It","/1VVeneRRPxfNzNHpIpku4gGERXK.jpg"],["movie:1100782","Smile 2","/cz189Pb1NF4sqjtzVo9143BTNFS.jpg"],["movie:300671","13 Hours: The Secret Soldiers of Benghazi","/DFR0W7HUJUTKfnagXpptwFOJFp.jpg"],["movie:190859","American Sniper","/sD9ynT5hDvpAhOCia8InPo5TRne.jpg"],["movie:310131","The Witch","/g4mHSm5sultGaNKoSq1RIHKgjal.jpg"],["tv:228421","Average Joe","/nBlEHQOZAITRsrSkh6GAyCJvI4W.jpg"],["tv:302519","Victoria of Many Faces","/yRlN27rYpplJ93EPRp82PJQLSLM.jpg"],["tv:245026","Wizards Beyond Waverly Place","/mz29Y6lpFvBNgQSFx1wus0T7qbh.jpg"],["tv:274671","The Beginning After the End","/376hydmxp1k2z2mD9QtXHl5Fn9S.jpg"],["movie:1502943","Night of the Reaper","/dOtYuoeBrKk7ltDhybOBjKDJT8.jpg"],["movie:1286185","The Carpenter's Son","/lEBAuhxxoE121HIUTusjsjF9gP8.jpg"],["movie:1269208","Wall to Wall","/lghmDUUttPCZYurB5jgIv64dVJ7.jpg"],["tv:102434","The Head","/jSA3JInvWvfNYXDvVMqJa8ZxwMO.jpg"],["tv:55808","Gogglebox","/9kXsMSK7dhzsP14xFd0BD6WDoIi.jpg"],["movie:1858194","Land Less","/kVfywnYmfu9prnSRAVA6ttlPobl.jpg"],["tv:85012","Homicide for the Holidays","/lidECSmNnn3TLYmMRYD30zI0su0.jpg"],["tv:283141","Lil Kev","/eK88tpm8BWdIQd8pGhfLTn06PcT.jpg"],["movie:414","Batman Forever","/cnjHjdBZTtrPHLurcqcxNp7jTUC.jpg"],["tv:75817","The Great Canadian Baking Show","/p0mUUiPVi2yLAtdykLYf2XDjumo.jpg"],["movie:1857506","Inter~twined","/ahuU0Edu9dJHa994gbq2jyY3imd.jpg"],["movie:1832","Dogma","/qpR9SIoLnx1NFvVtmxRPNmKKZTu.jpg"],["movie:1773006","Mr. & Mrs. Christmas","/kyemcB4xpSSL5lJw27DYAnWKQ74.jpg"],["movie:739405","Operation Fortune: Ruse de Guerre","/fjoUZgtwNie2nMwmNanGFjh3wkY.jpg"],["movie:774370","Dog Man","/n2xp8qZVXFNI1dWFvoyjaLnPhW4.jpg"],["movie:1801350","我的身后是祖国","/6LFqa8GpBJMVeef46vCiZrIEdqr.jpg"],["tv:275200","Ant Anstead: Born Mechanic","/gi3zRweB9RUrMLPyHF759suOjv7.jpg"],["movie:522938","Rambo: Last Blood","/dgohFUrEvFXYBgFYNJk7YfKMOfv.jpg"],["movie:2280","Big","/hFemeJHpYTitoaFBfjwClILYMFt.jpg"],["movie:19912","The Final Destination","/lK7UqShyDzOEXgQO4YwqaBksbDg.jpg"],["movie:296524","Deepwater Horizon","/hlLvuQbXuVKOW3UJxsZorhT9LKX.jpg"],["movie:3021","1408","/1UYCLedjLfzM2wnuUERd1gEv0kD.jpg"],["tv:557","Camp Lazlo","/1W197SPATEHKHRaHgFvAv8InVpj.jpg"],["movie:6075","Carlito's Way","/ecKCt8tb0qxgCqyzgJypJu67QjG.jpg"],["tv:117030","We Baby Bears","/uNwl4q6ITeRp99v9qR429RyBTqH.jpg"],["tv:279172","90 Day: The Last Resort Between the Sheets","/stXM6lsmhyqdfRdD0JaklpG10Ir.jpg"],["tv:2396","Punk'd","/2nWn4HP3K4PQ6PDNjfKv4XWrLHE.jpg"],["movie:399402","Hunter Killer","/gtb7yp5XErBWdntMZonPQuyMAwA.jpg"],["tv:58981","The Thundermans","/iVZHi8vnUKcEizJtDT0WcBC5Omw.jpg"],["movie:11451","Herbie Fully Loaded","/fYLb0p1DZ9CFQkzvjiCDFNjgIQ4.jpg"],["movie:97","Tron","/qE8jNlH9eb6XRWxC0cDxSwGoydv.jpg"],["movie:417384","Scary Stories to Tell in the Dark","/kQOGKRzgSQDjPDtRYpKxISHm12i.jpg"],["movie:688","The Bridges of Madison County","/6I3lo1acSKh6ENEXe7Xo2yBvLcd.jpg"],["movie:956842","Fly Me to the Moon","/vAIWTnUEU2E91hiy2JOrtmlHKJb.jpg"],["tv:223418","Alone Australia","/vBt3OUzHVDgAdPFkFnOh054L2Tv.jpg"],["movie:622","The Ninth Gate","/t9qsJxzgFZzkdlzFO6tD1FcrZZL.jpg"],["movie:77174","ParaNorman","/eEyVVSJBdC1bCvVMNGA75hrujoC.jpg"],["movie:338766","Hell or High Water","/8Rd42UnaKId7mBJFvXnZJageF2q.jpg"],["tv:315610","Proud","/h1JdgjfkGJPBuSblmLIeEFjO9kO.jpg"],["movie:51162","Winnie the Pooh","/6JqsdAma2cMTkiWXmDJlr7qMDvk.jpg"],["tv:327814","Final Project","/zmmWqsgJUEvrCLIhsMcCqwP1NsT.jpg"],["tv:6673","The Marvelous Misadventures of Flapjack","/hMii0RWGbSwnfT1GotjULez2yng.jpg"],["tv:126308","Shōgun","/de3OlsmAOAlvPHJnePWrt71eDt2.jpg"],["tv:228436","Vida the Vet","/4mbjQB7WkhdkhA8tnricxZPthbB.jpg"],["tv:272021","Way Too Early","/72lgdlRJH9blCTyofSrW6tdyA9v.jpg"],["movie:336560","Lake Placid vs. Anaconda","/hHH4RFr59XGBTvlFmmz2aYHg9ub.jpg"],["movie:746","The Last Emperor","/1zBi20b6htCVtXC0A15RUOEBHUD.jpg"],["movie:16871","Drag Me to Hell","/hFDtUh5C1LyCyepkd9P6AfapJam.jpg"],["tv:1480","Ally McBeal","/zMz6ZGi6uGbphSx7vSFmGx02Dcu.jpg"],["tv:280110","My Hero Academia: Vigilantes","/8vG3nZGDLyb0e5JheKGrWEiiIUK.jpg"],["movie:957452","The Crow","/fJdaCQoX6tmuzqpmVvbo8D8F0TX.jpg"],["movie:134","O Brother, Where Art Thou?","/khDeaeNAesIER4xJpShHYIIjKXI.jpg"],["tv:223500","WIND BREAKER","/uZsX5nSIuETnt2n2POKoS1WRvR.jpg"],["movie:13382","Rudolph the Red-Nosed Reindeer","/e3H19eQI6ZgwZK8cfT5RPupQouI.jpg"],["movie:2310","Beowulf","/xT96Xv09xeUthvF2i05IfUQtqiQ.jpg"],["movie:10865","Atlantis: The Lost Empire","/1yAxDNoUjnv8ApQ5uzktDagZJI2.jpg"],["tv:92649","The Ghost and Molly McGee","/9BfTNfFtM77QSYRiJp1CmiXolxf.jpg"],["movie:462","Erin Brockovich","/dXFAVq32n2f19iICIuxod6H2adX.jpg"],["tv:31736","Eyeshield 21","/zhBEeEVAndyi5g9SAg2xXJBS8dM.jpg"],["movie:631842","Knock at the Cabin","/hegMHNsxYGlGgVgaGz9FqxPqImr.jpg"],["movie:264644","Room","/nNUmSF50ISSMndJA7y4HhuAvyTV.jpg"],["movie:4133","Blow","/kHS6DwSQj8S519W7hB8FnYJHXSj.jpg"],["tv:63210","Shadowhunters","/vvY97D8QaMFIgMV9t8CvQfYB0kG.jpg"],["movie:320","Insomnia","/qFdhR3oWZ40Ls9iCa70xDMcIk5L.jpg"],["movie:484641","Anna","/9NQcCUzgcogxYqpcC6DTjVILUE1.jpg"],["movie:527641","Five Feet Apart","/ixtfJ1Z0Kg0hJVtXRqLpFYUzxKI.jpg"],["movie:16119","Cinderella III: A Twist in Time","/1IYskKF1deXzVKaQcwBMLyh5r1d.jpg"],["movie:9614","Happy Gilmore","/kqUOIuZkL7310xQZ9bqAAcuzEYI.jpg"],["tv:126565","Um, Actually...","/yUOMCJ3oC7WQOX0G1xamUHiSwTy.jpg"],["movie:441130","Wolfwalkers","/jz0idmnGZxHqY23xQDUOuWd9JWP.jpg"],["movie:644495","House of Gucci","/nGN5P9Na5ovi5K0LotcRydm6fCV.jpg"],["tv:657","Rocko's Modern Life","/kuiJbDlxrqEcfJGD8tSBk0BcIA5.jpg"],["tv:131033","Krapopolis","/nRnOaXm7p2sBoA5cqsKpyOS12R3.jpg"],["tv:46639","American Gods","/fK0NgZdPEAVrPKZtjj1bhO8Aicy.jpg"],["movie:535581","The Dead Don't Die","/tpDEQQYWOfUhJGfJivR6T6N7VRA.jpg"],["movie:43539","The Next Three Days","/hVHCwrDEjcEmn7NFJiXG1gMix2Q.jpg"],["tv:3476","Inspector Morse","/7kENzLoPD4WLQV4Qe2L6rLpdyKb.jpg"],["movie:11918","Superhero Movie","/i1kEPaqXfWFPZscc4icD14Y3MKk.jpg"],["movie:1955","The Elephant Man","/e1pxC4qHLL0uc1Num5jek3GXaK3.jpg"],["movie:9273","Ace Ventura: When Nature Calls","/rVHchAmOEQQ88oJX4hK3Ua6yBYz.jpg"],["movie:11906","Suspiria","/7azZ1mHhnSuG1u72vHfTHGMADio.jpg"],["movie:11072","Blazing Saddles","/gPSmjSYvY6eNpkhd5UBdldaK2CI.jpg"],["tv:1242","Greek","/cpYYKq1TlEuTUY1RKOvfVkAJOeB.jpg"],["tv:234","My Gym Partner's a Monkey","/m530zu12mpjhkO5F62jyqJZzGtT.jpg"],["movie:2163","Breakdown","/vMahK5aLyPzrc1zVxmS7bGfY94X.jpg"],["movie:501170","Doctor Sleep","/y7Ukc2NKeKtm0ggEAs4rgCz8Gci.jpg"],["movie:9043","The Family Stone","/6pu65hXLmXA34nBV203fpxtD6zZ.jpg"],["tv:112063","The Mighty Ones","/gnVqrUTDWSCNz1678vhiZXAJOrB.jpg"],["tv:67141","The $100,000 Pyramid","/wVDpv4kvwxGkUyr20LrOoVZKUtW.jpg"],["movie:396194","Ennio","/4buzB5Hi80If9FS3AgOkF6BeH3S.jpg"],["movie:49524","R.I.P.D.","/dXhMxAz56xZ2Ym3VxH42AHbEpVI.jpg"],["movie:60307","Diary of a Wimpy Kid: Rodrick Rules","/kyrEuGedwgqcSuVkvR866wadPjg.jpg"],["tv:504","The Ren & Stimpy Show","/gswPQt2j22dzLY9nvhqI5flOCn5.jpg"],["movie:12437","Underworld: Rise of the Lycans","/ijaVrtIP6OhPW2KRogUbYwcL9gY.jpg"],["tv:305163","The Daily Life of a Part-time Torturer","/fhESapQOE9S0WeVz7llWuPpnWMk.jpg"],["movie:17379","Last Holiday","/3RxgKxEm7dO53hwQbf1XMIw4x7b.jpg"],["movie:663","Saw IV","/pjNDU6SF8M8BMDXhQMKnekGUFip.jpg"],["movie:13179","Tinker Bell","/s3hpuiDFt8DatyCIYvyPcYNPhSh.jpg"],["movie:262","The King of Comedy","/8kOJj0Vjx8vCwr2q5F5VS3yVUEQ.jpg"],["movie:850165","The Iron Claw","/keRYjB8GZCBkdqe1tcim14U8vA5.jpg"],["movie:38408","Life As We Know It","/rExyUFFYJ8Vgb69zKvs9rNgi3Rj.jpg"],["tv:652","What's New, Scooby-Doo?","/z1nYG9o78i4lZ4nVTzA7ePVJfnD.jpg"],["movie:18311","Days of Being Wild","/jBZyL3zcvXsaeUkdFWeZxQZmxnE.jpg"],["tv:18053","Nurse Jackie","/j4x3ik3ABB10ptjgKjzok620cUI.jpg"],["movie:299534","Avengers: Endgame","/lffEOwsdyUgVghJhDNoy9LLJrRK.jpg"],["tv:1399","Game of Thrones","/xyBrBjmcHJYRdLpTARamK9L0pYo.jpg"],["movie:694","The Shining","/fHHp11clYsuNLy5Bjof5strLA50.jpg"],["tv:220102","Spider-Noir","/vhQPKrDCqsfDdBNlg8ompbjYeoI.jpg"],["movie:533533","TRON: Ares","/uTeWVW4mmafuQTIqJhXcQ83t2zV.jpg"],["tv:60603","The Curse of Oak Island","/m5Vqh9qjKmFi51VyB2wh1XLykEY.jpg"],["movie:934433","Scream VI","/ii5TJE80miHXeQeNUpxss0SqtxA.jpg"],["movie:1642859","Iron Maiden: Burning Ambition","/b6dzPNcQMKN3xMDf8P0pGteEdBo.jpg"],["movie:2501","The Bourne Identity","/t0y3K6gUltE5bvHWNpSHlX9t5Jj.jpg"],["movie:1461254","Salmokji: Whispering Water","/pty2hQlrKL2I0gMEEraMbWdJLwB.jpg"],["movie:9820","The Parent Trap","/aM4vZyPr1F3TEinXA2MRAzljgUN.jpg"],["tv:94954","Hazbin Hotel","/bi6wof8m2p1d74zNW4nYdqPtphK.jpg"],["tv:251597","Bookish","/h0nkCUMCjYEGpDJfe0n4pRx7gLk.jpg"],["movie:585245","Clifford the Big Red Dog","/cgC9VXCkQmYVAAsK0PA24iUZswK.jpg"],["movie:297761","Suicide Squad","/glWCqLOuJTFKSLkX5C6gbG0jovd.jpg"],["movie:1098006","Fountain of Youth","/xRFEEGVvPgWqXAe5VA8AnoHxLuY.jpg"],["movie:1217690","Homestead","/5HF9CqRKloSnQsIiUAViQnNEti2.jpg"],["movie:1156593","Your Fault","/3om3vt1GC3hd5pOerSt9MC234f4.jpg"],["movie:51739","Arrietty","/b49Fl7cRG8ScvkF7yuCSob58V5T.jpg"],["tv:3218","Caillou","/5sOvfK6UIREGRlFqi3GVKlSe7mB.jpg"],["tv:62","The Challenge","/4BjMapzgYhoXXxC7dhsS6Y268UL.jpg"],["tv:258579","Let This Grieving Soul Retire","/b3Zsy83aaq3lXKNrK0mFI5ZOaqf.jpg"],["tv:60989","Married at First Sight","/sl2a6AYDzTNOF3ecQO5l9ko8XYB.jpg"],["movie:75780","Jack Reacher","/fDmxms6GehZ0jdcPLBN0l8MpSfa.jpg"],["movie:8363","Superbad","/d5BP41uK68d9Yd5RZBIT4S8C7qz.jpg"],["movie:691","The Spy Who Loved Me","/2rFvFzxNdnEpCz7vGMK0i6b3esY.jpg"],["tv:241388","Eyes of Wakanda","/vxxGsAjhuN9PDDXQl3bBoLtZri8.jpg"],["movie:433","Mary Poppins","/vw63RLtfBmhumNa8XSyWD9PqO07.jpg"],["movie:9340","The Goonies","/stMVhkZjk9nwGEGE7okK1e0Z6AO.jpg"],["movie:324852","Despicable Me 3","/vEhcJnYEXgiLrvG3VMcUP99Y25t.jpg"],["tv:1950","Everwood","/30I33fBY6CdXWi5i3iOlJEKXjfJ.jpg"],["movie:705996","Decision to Leave","/2fUJaStfJoFliBnXnTbsiiJfvdf.jpg"],["movie:388","Inside Man","/g8fQd0VQDZx0te6E9ejWkye4GoM.jpg"],["tv:63164","Sgt. Frog","/zA6zoiW9S4U1LjtR0njUKRDHWwA.jpg"],["movie:91586","Insidious: Chapter 2","/lzAoAXmPM5eDezGyakBL3oFPug9.jpg"],["movie:975335","Magellan","/xUHZwK3NGxYVgGmhovQA0y2rj9X.jpg"],["movie:897087","Freelance","/ow5z2yWnSb5J2wQWAgGYbO0nBcw.jpg"],["tv:310800","Siren's Kiss","/u3D267iKNvi84Z7aA9KOecLFmFo.jpg"],["tv:2942","The Tudors","/2RutLFSmKL9mfRSZHJWhZ2jhPaP.jpg"],["tv:634","Who's the Boss?","/6pZcmD61NxXV8mhuthal6qOJgSr.jpg"],["movie:11220","Fallen Angels","/p59dhIltEZ0MBU9ODlR64sXkQ0x.jpg"],["movie:107846","Escape Plan","/eKAqVU43nimdIy8GIDgabEfabvt.jpg"],["tv:47035","Uncle Grandpa","/qo36qQ5PQEfK8AMqjOV3JGhuC9C.jpg"],["tv:2723","Samurai Jack","/dKnAuoc8cmdD2GjhlNfrn0mDlsG.jpg"],["movie:850","A Christmas Story","/kMFYGJiuTnfIZEAUj4yjTHT2EBw.jpg"],["movie:1954","The Butterfly Effect","/plWNzKA57ISELOMbYsGdWmt9ojL.jpg"],["movie:709","Licence to Kill","/fSnzLeyNgPm5hKzztr0844iLTMx.jpg"],["movie:424783","Bumblebee","/6WFOKsqhtf15NalkowPqFpnkRn2.jpg"],["movie:136799","Trolls","/bcFuqueMYxkwWFKwdO54cFbxbCC.jpg"],["tv:1054","The Young and the Restless","/jmqsLm5Jof153B7SE76Zb9yFNUB.jpg"],["tv:3934","Mickey Mouse Clubhouse","/fsuEu1jSWz8DnWovExcDpM9mjJH.jpg"],["movie:7443","Chicken Run","/bx9YxNXIMgCNtDGXImYo9kaU2cO.jpg"],["movie:682","The Man with the Golden Gun","/9k9fo6C0lMVfFfIjP90bveEewh5.jpg"],["tv:4271","Farscape","/3j7e9BNX9u3VOhzWExFgYdrRABh.jpg"],["movie:24021","The Twilight Saga: Eclipse","/nOejFY4FsrmZB1hGzkm827cYvtl.jpg"],["tv:2405","Johnny Bravo","/w6Im5IkxThJ0ZBccFjwzFbsd4if.jpg"],["tv:21641","Good Luck Charlie","/ypfffhGkmZSgr9xxlWCxCrBInPl.jpg"],["movie:9928","Robots","/5mYdZBZo3PGqQ1gGIiwb3QEC5fm.jpg"],["movie:9603","Clueless","/vznH0sXgmHnLbbkp0ZG67nWYUB0.jpg"],["tv:46880","The Fosters","/fn2mu7Yu4ILLXcYNb8nbcXgQd2T.jpg"],["movie:241259","Alice Through the Looking Glass","/pl2YJqo2lxkFKRtIW7lOsiPCdXd.jpg"],["tv:105197","Variety Studio: Actors on Actors","/xt8bzXBzTekOVLN9vIcJ01ZiCCT.jpg"],["movie:807172","The Exorcist: Believer","/tDJVbycZ9KGBLISq1SiBiZj2fBQ.jpg"],["movie:302946","The Accountant","/5WzDZorFJCHyYHvAkYIAlIXWuUe.jpg"],["movie:75","Mars Attacks!","/v2xclTnEXFUsuv2iI5fx2jM8Bnb.jpg"],["movie:667","You Only Live Twice","/2i9S68taBn9cbWSFeijX2SJsWUi.jpg"],["tv:15804","Batman: The Brave and the Bold","/57q28LASuGecIY0lS7hHyya0L00.jpg"],["tv:43901","Longmire","/eGG09VXrl8dvl3SjG3rbDLuJ3fZ.jpg"],["tv:95057","Superman & Lois","/1Pgd3CubII7NG5ULdoMWFnYyStM.jpg"],["movie:1369","Rambo: First Blood Part II","/ckLvbtslkBnkRivTVEZ5TFfEkDH.jpg"],["movie:36643","The World Is Not Enough","/sJ2kODZDEx5reXZPEkfLojWRGH2.jpg"],["movie:786","Almost Famous","/xaoluC6b2tpvbvDygqhqP9quEOH.jpg"],["movie:4108","The Transporter","/cSF1I7P2rQqT88Q0SsH85ItUDtA.jpg"],["movie:203801","The Man from U.N.C.L.E.","/fcrmV5zpT0VlFr2olt5k5YQpuua.jpg"],["movie:83542","Cloud Atlas","/38TnqiMcKIdlJqHn7FcmdLmJ0Ct.jpg"],["tv:25117","Tomorrow's Joe","/bD5PahZGNeDh0ycWYJUkgWRAXis.jpg"],["movie:62764","Mirror Mirror","/mwjT3VgCWgPrFmrtMbZnVsrfEAj.jpg"],["movie:499701","Dora and the Lost City of Gold","/n9lOuPxdnb6YceTjePhOBAJggOm.jpg"],["movie:699","For Your Eyes Only","/hcKFLhihbCB2LsahXwDrYUAbjLV.jpg"],["movie:9837","The Prince of Egypt","/2l6zzSz5BE3URT06FJvVAsGOhgD.jpg"],["movie:1452","Superman Returns","/u6JJsNO4p7ohZssydScVSqAhTCe.jpg"],["movie:196","Back to the Future Part III","/ulTTmxUUh92z06NXAAIhwQNrV9Y.jpg"],["movie:664","Twister","/2eYxvXhDeCSzrA5XLItzsrTbAwW.jpg"],["movie:1198984","We Bury the Dead","/jzTAHnSehzDWvDq0TufqM7rj0PT.jpg"],["movie:8656","Deep Impact","/vvp81DNqhtfQY0xPF0acaavsXOb.jpg"],["movie:283566","Evangelion: 3.0+1.0 Thrice Upon a Time","/n5jr8rFwVmg2YWIL4y5HZOJx5C3.jpg"],["movie:764","The Evil Dead","/e6EbWBJDlpKrYIdNZyJvMLLePJp.jpg"],["movie:1575438","Finnegan's Foursome","/gSfy4OVFT4ftdV5rmUuFT6zFqoW.jpg"],["tv:85948","Star Trek: Lower Decks","/cZ2MVDyp4Mt0SLfXlXHaHNz8v9k.jpg"],["movie:1493","Miss Congeniality","/ucJV2LSJQeZPWhFMtpMuNHnBlIT.jpg"],["movie:1537084","Three Wisest Men","/8CdK9p7laDsX2h1rPginOoxsnnf.jpg"],["tv:97617","The Misfit of Demon King Academy","/j5HveqHVj5zkItpHHPBP6XdsLrI.jpg"],["tv:46786","Bates Motel","/aQX13hyNAIE9CogGB2b6ZDkTmHs.jpg"],["movie:1462871","33 Photos from the Ghetto","/jXlo9zc1JuXLVUe49ugAySO0qcT.jpg"],["movie:39538","Contagion","/sBhOBTHyD7H38TgkbH5sNQ47qn1.jpg"],["tv:59960","Big Brother Canada","/q8TLl8Lqidi1lOdPoAstuwBkAJ3.jpg"],["tv:85949","Star Trek: Picard","/1Ub0dpudjYZzKKBh3jw5PMLczmn.jpg"],["movie:2758","Addams Family Values","/u1kYwbAWhoPEoIpMpUHhEdyzL4V.jpg"],["movie:917496","Beetlejuice Beetlejuice","/r14GYnHxLT2EAP38JMPu8aRIGrr.jpg"],["tv:31499","Fish Hooks","/xdTB7Mk1uxan1leQvC9BL7Rgj7s.jpg"],["movie:8413","Event Horizon","/7yjkj6gJHxUKKvdxySLkvtQ1HmE.jpg"],["tv:326","Red Dwarf","/1v8En1kVu2khiiYuilegVFR7pIY.jpg"],["movie:877817","Wolfs","/7xvnwLZ9SNWTXh5AOe9GKJPOKDI.jpg"],["tv:3498","Wizards of Waverly Place","/qkCcydVDQy7xgo9PvlODthrSiMq.jpg"],["movie:11674","101 Dalmatians","/k6y98mRfqjZHMTanTtcPJu42SrW.jpg"],["tv:283888","Kujima: Why Sing, When You Can Warble?","/kyOjRDlph64ObGEL1WRbY6G5dO9.jpg"],["movie:698","Moonraker","/nsn5kdO5HyVB7zt4zypUYcOYlIj.jpg"],["tv:254653","The Thundermans: Undercover","/jjGJvt3UFHYT309InBC8cnLPYI6.jpg"],["tv:85349","Amphibia","/kfo2jPmyCUPsBnMSrO881oAfqTC.jpg"],["tv:304820","Always a Catch!","/182kZtjDeuJdJxBfjMlzRzK2jgV.jpg"],["movie:924","Dawn of the Dead","/eEfhUZfRyXJjFf6Rs5hp0GlI7wR.jpg"],["tv:281042","Food for the Soul","/jakNTH7uC33j50GlbUjwZsCKRd.jpg"],["movie:59967","Looper","/2jOTrgk7stU9gn2e1oG0QI5te8E.jpg"],["tv:75006","The Umbrella Academy","/nFrpxJPyTFON9qCD7IxrQAyJEI5.jpg"],["tv:4303","Superman: The Animated Series","/gT17JEgTTn4HBK36p8wHdKYKbeS.jpg"],["movie:242828","When Marnie Was There","/s1GmfnnZTlTVn28pk052LlBy06B.jpg"],["movie:152","Star Trek: The Motion Picture","/iYDjZQhyOKoZnBMpJu91ZSlTCav.jpg"],["tv:78173","Dragons: Race to the Edge","/wPW15b2NAOAL7s93xpODH6ut5Ax.jpg"],["tv:62117","Younger","/9TxG1AAM3TjuwYJWioTKAb3Y4Ju.jpg"],["movie:595","To Kill a Mockingbird","/81StVHLoqmBWcFYgcSlRufSTZVL.jpg"],["tv:80006","Good Trouble","/9aoMZRvJAxtmSz7o6fx5yWjTr8M.jpg"],["tv:255868","Dream Productions","/wTxXaUfYpSpcpeAtjqThXqkaM3K.jpg"],["tv:4613","Band of Brothers","/23GjGDQdMHW5C2UYwSV00fE3FNi.jpg"],["movie:8078","Alien Resurrection","/apdgD0jMVALkUg2AXBdcf2Dfpw8.jpg"],["movie:440","Aliens vs Predator: Requiem","/oiWfGYrBZtnaWow8yyR0CrsVqse.jpg"],["tv:2902","Queer as Folk","/69weP3TYYhD1JWSrKwp6lS7t7jn.jpg"],["movie:2268","The Golden Compass","/lnbAHh4HcqvqPWS9UndugU5kJB3.jpg"],["movie:117263","Olympus Has Fallen","/pbCwcvGagWIJrP8jOb7STcftFE5.jpg"],["tv:286984","The Banished Court Magician Aims to Become the Strongest","/uwyqfW3jx96kBGi27xdpWTRCjWQ.jpg"],["tv:67175","Elena of Avalor","/qzaXCPFQ2Q8Y9P1V7M5O2MNp66l.jpg"],["tv:2355","Lilo & Stitch: The Series","/tb2Md4ixE4At3g5HtONL2Q2gUAe.jpg"],["tv:279041","Speed and Love","/5OEIwfo4pu6zad36r4sl6OaWwRw.jpg"],["movie:213","North by Northwest","/69hLqlynHm0JUocBqPm9HZWuyfI.jpg"],["tv:72071","The Chi","/cFXBXRmS18J9EoQuqNB1y51lxLb.jpg"],["tv:62875","BUNK'D: Learning the Ropes","/5mPmXhPY5rXrAuOUX2mykWz8mgd.jpg"],["movie:1903","Vanilla Sky","/5wqFdapzffnj2Iw8z5F1NVaEMpB.jpg"],["movie:10439","Hocus Pocus","/lGMXp0O8G6ILIp87Q6voiqJscqw.jpg"],["tv:86848","Evil","/dTPdkrV00uuApyRFVGDxtTEVbpZ.jpg"],["tv:15632","The Cleveland Show","/uCqPWFxH0Pb5lgXahcEnNtgg2oB.jpg"],["movie:10096","13 Going on 30","/kcfpEqDnKStgVgNDtVdqK9TzkB5.jpg"],["movie:974573","Another Simple Favor","/eRkBZExfzvFYIiRHlG7kfZoLLPa.jpg"],["movie:8321","In Bruges","/r2KLJsQ9k3A3zE0LgAeMHDcLksd.jpg"],["tv:39107","Bubble Guppies","/5hTTmX3ONS3t8FUrOIh0uLMUibq.jpg"],["movie:16996","17 Again","/YaF17rK71bGS9sTQ2l5KARn7nh.jpg"],["tv:236994","Dragon Ball DAIMA","/mPkjI1Fwq4yvLXN0OGUJPR1PSZJ.jpg"],["movie:10330","Freaky Friday","/oRqXx47Nal4eUQ4g7Le6wQL2P8L.jpg"],["tv:46879","Mickey Mouse","/bLICmQ3FT7mdEqZarAWZkEPaM8a.jpg"],["movie:10228","Pokémon: The First Movie","/r6CER7IcLMXync0MJKk1kaQAngi.jpg"],["tv:60866","iZombie","/pBXLN8N52ltupTI3NGMpIywcDTH.jpg"],["tv:38974","Jessie","/a4JyhbPlPWiFpywVhUPSOARdOBY.jpg"],["tv:72089","Puppy Dog Pals","/ziVb61RKgSseya8ehiX8pemvaQx.jpg"],["tv:80752","See","/e1rH8uU1ZMvTX6TykP4MATgrOFj.jpg"],["movie:1272149","Bridget Jones: Mad About the Boy","/o3zL3oNNX9Hv4EaQGiZOco9eiXW.jpg"],["tv:1406","Deadwood","/9dnONatdzmji7JKQQSCUhih41wR.jpg"],["movie:437342","The First Omen","/xzBic1mOqqFqQiFdDpk3uqGKtUt.jpg"],["tv:61599","The Librarians","/1nahQPlWV5T53LGb2T1I3LbGOR5.jpg"],["tv:128904","Dark Winds","/pOLxcd5XhsXxrq9pGHOtHw3HRyl.jpg"],["tv:220074","Flex X Cop","/zxt9xiPpdLg2xOkT8pOdBb9tXXT.jpg"],["tv:1999","The Comeback","/5q04IgJAwjPiKsXNcq5Gjm49jiV.jpg"],["tv:87150","Dream Home","/uw2uyGHgDqHRrEa6o7jmlYkfFAN.jpg"],["tv:110381","The Real Housewives of Salt Lake City","/vIGQVGprMf32XUA2xLATvNsa89z.jpg"],["tv:5146","The First 48","/48YcqBIy9AxowLuo8sUsqlJhcbt.jpg"],["tv:256953","Bluey Minisodes","/gTUchPHmNjP48jIkrBPfgg4czVE.jpg"],["movie:1268609","Pavane","/eukbp831bJAsTF1oXKOBSaqLGXK.jpg"],["movie:1278983","Under the Stars","/cMJsUNTf4xEuwsnlRYyt2MFL3Hp.jpg"],["movie:1185528","Legends of the Condor Heroes: The Gallants","/zCpfUGxPSaWtRfTva1VX62K9WkS.jpg"],["movie:76170","The Wolverine","/s8T3z373yJU0vupyJlQPQCjJBvX.jpg"],["movie:449443","Den of Thieves","/xrmOIOxivuu9IIQqBkRzYjOkDHa.jpg"],["tv:279836","Clean Slate","/xNa90kh5CrRmkXqwkrPPY06WpZB.jpg"],["tv:276880","Please Put Them On, Takamine-san","/teI30kDRuIRduxukupSh9WRAxqP.jpg"],["movie:1551003","R.L. Stine's Pumpkinhead","/dW7I5orYTLm7bEvQmZKSkyPObOl.jpg"],["tv:241275","The Last Anniversary","/uyE1E8FB9VFgFbCmzI9cOQubBJF.jpg"],["tv:67026","Designated Survivor","/u4aaz8rH7zu0fWJey8EkROCqVcE.jpg"],["movie:1482165","Bloody Trophy","/3BdTgwpQZmvoCWP4J3mSWO0Vlxk.jpg"],["tv:253321","The Better Sister","/fCLnEZGPfZMcWqyGynyyFjQ0lc8.jpg"],["tv:202308","Alert: Missing Persons Unit","/er1Bz4uzBDNWnQKJS3Y1g5mDxTr.jpg"],["movie:501907","A Beautiful Day in the Neighborhood","/mTeY25K5pp1wO9ISp14gjM24yD.jpg"],["movie:1059073","Winter Spring Summer or Fall","/hcGbAs1jkEgOyF85473KlmiVTQ6.jpg"],["movie:1773286","The Snowflake Effect","/eKmmQhXEfn1Jv1meZQsntznHg9J.jpg"],["movie:1682440","Christmas by the Spoonful","/cbaAom8C8rIS9V5T9nQvURznjoo.jpg"],["tv:305016","Tournament of Champions: All-Star Christmas","/hABkvZchOLcZMePYklnDmLlFcaf.jpg"],["tv:344150","Good Morning STARTO","/oeC8cQWz3teWfClQ8gAJvksNlhc.jpg"],["movie:1773195","Winter Wonderlanes","/bSm83BO7EVh0MkYwJ2q3aT3C7wT.jpg"],["tv:218344","Blue Lights","/yM2GvoIlK8QX1BDfP572vofCmqI.jpg"],["movie:87421","Riddick","/7dlup4brptOJJ0h2ObUA7kOZkvp.jpg"],["tv:130103","Salon de Nabi","/c6eLkf3qPpF4wH7XKCpQm14MFZK.jpg"],["movie:1562777","The Stunt Driver","/5GHGegwjUrX1euGolMCuESvHW7O.jpg"],["movie:10358","Zack and Miri Make a Porno","/zgeIyvSerOtg7z3KYkTxFd4X1yX.jpg"],["tv:139541","Binge Queens","/6tGCFnNWxlukLmwnLG8HMxqhsVM.jpg"],["movie:1715","The Cider House Rules","/2lxr3hhOLgWgarB2rXFFhdb8Vdd.jpg"],["movie:2039","Moonstruck","/1Za5YlRMkonlJP9Kxx7BOjDWJhP.jpg"],["movie:974931","Totally Killer","/hxTZ0j5KKx9YfUk1cphfsnOhqQC.jpg"],["movie:11850","Invasion of the Body Snatchers","/mFuD8iLJ8KeCbWhc04xYBJGTJGf.jpg"],["tv:77493","Shakespeare & Hathaway - Private Investigators","/xSDP5Cny2XxoIC8toZnHNAFE2pM.jpg"],["movie:6466","Freddy vs. Jason","/8dkD13xlSr51S6xCjDJB6F4Q7Ax.jpg"],["movie:639721","The Addams Family 2","/qsQn1dMeMQIcYSkcLfO7XwNJ5um.jpg"],["movie:293767","Billy Lynn's Long Halftime Walk","/bMEjgQJlPo22lfXq4j5jwLbfFXW.jpg"],["movie:504172","The Mule","/9qqOROQB1j03u8xxzRY2JMzkhUp.jpg"]]
VISUAL_PILOT_TITLE={path:title for _,title,path in VISUAL_PILOT_JOBS}

def user_title_evidence(path,title):
    if VISUAL_PILOT_TITLE.get(path)==title:
        return {"method":"visual-review","reviewed":True,"title":title,"source":VISUAL_PILOT_REV}
    if USER_TITLE_REVIEW.get(path)==title:
        return {"method":"user-visual","reviewed":True,"title":title,"source":"user-confirmed-revalidation-46902416739"}
    return None
PRIORITY_KEY="movie:1400940"
HEAD={"Authorization":"Bearer "+os.environ["TMDB_TOKEN"].strip(),"Accept":"application/json"}
PUB={"Authorization":"Bearer "+os.environ["PUBLISH_TOKEN"].strip(),"Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28"}
FAN=os.environ.get("FANART_API_KEY","").strip()
TVDB=os.environ.get("TVDB_API_KEY","").strip()
PIN=os.environ.get("TVDB_PIN","").strip()
HOSTS={"tmdb":{"image.tmdb.org"},"fanart":{"assets.fanart.tv"},"tvmaze":{"static.tvmaze.com"},"tvdb":{"artworks.thetvdb.com","thetvdb.com","www.thetvdb.com"}}
ALL=set().union(*HOSTS.values())
cv2.setNumThreads(1)
def get(url,headers=None,params=None):
    for i in range(3):
        r=requests.get(url,headers=headers,params=params,timeout=25)
        if r.status_code==404:return None
        if r.status_code==429 or r.status_code>=500:
            time.sleep(2**i);continue
        r.raise_for_status();return r.json()
    raise RuntimeError("Provider temporarily unavailable")
def safe_url(u,provider=None):
    if not isinstance(u,str):return False
    p=urlparse(u)
    return p.scheme=="https" and p.hostname in (HOSTS[provider] if provider else ALL) and not p.username and not p.password and p.port in (None,443) and not p.query and not p.fragment and bool(re.fullmatch(r"/[A-Za-z0-9_./%~-]+\.(?:jpg|jpeg|png|webp)",p.path,re.I))
def candidate(provider,url,language=None,width=0,height=0,votes=0):
    if isinstance(url,str) and url.startswith("http://"):url="https://"+url[7:]
    if not safe_url(url,provider):return None
    return {"provider":provider,"url":url,"language":language,"width":int(width or 0),"height":int(height or 0),"votes":float(votes or 0)}
def tmdb_gallery(kind,ident):
    data=get(f"{TMDB}/{kind}/{ident}/images",HEAD,{"include_image_language":"en,null"}) or {}
    return [candidate("tmdb","https://image.tmdb.org/t/p/original"+p["file_path"],p.get("iso_639_1"),p.get("width"),p.get("height"),p.get("vote_average")) for p in data.get("backdrops",[]) if p.get("file_path") and p.get("iso_639_1") in ("en",None)]
def maze_gallery(kind,ids):
    if kind!="tv":return []
    imdb=ids.get("imdb_id");tvdb=ids.get("tvdb_id")
    if not imdb and not tvdb:return []
    show=get("https://api.tvmaze.com/lookup/shows",params={"imdb":imdb} if imdb else {"thetvdb":tvdb})
    if not show:return []
    ext=show.get("externals") or {}
    if not ((imdb and ext.get("imdb")==imdb) or (tvdb and ext.get("thetvdb")==tvdb)):return []
    data=get(f"https://api.tvmaze.com/shows/{show['id']}/images") or []
    out=[]
    for p in data:
        o=(p.get("resolutions") or {}).get("original") or {}
        if p.get("type") in ("background","banner"):out.append(candidate("tvmaze",o.get("url"),None,o.get("width"),o.get("height")))
    return out
def fanart_gallery(kind,ident,ids):
    if not FAN:raise RuntimeError("Fanart credential missing")
    remote=ident if kind=="movie" else ids.get("tvdb_id")
    if not remote:return []
    data=get(f"https://webservice.fanart.tv/v3/{'movies' if kind=='movie' else 'tv'}/{remote}",params={"api_key":FAN}) or {}
    categories=("moviethumb","moviebackground") if kind=="movie" else ("tvthumb","showbackground")
    return [candidate("fanart",p.get("url"),p.get("lang"),votes=p.get("likes")) for category in categories for p in data.get(category,[])]
def tvdb_gallery(kind,ids):
    if not TVDB_HEADERS:raise RuntimeError("TVDB credential missing")
    remote=ids.get("tvdb_id") if kind=="tv" else None
    if not remote and ids.get("imdb_id"):
        data=get("https://api4.thetvdb.com/v4/search/remoteid/"+ids["imdb_id"],TVDB_HEADERS) or {}
        entity="series" if kind=="tv" else "movie"
        found={r[entity]["id"] for r in (data.get("data") or []) if isinstance(r,dict) and isinstance(r.get(entity),dict) and r[entity].get("id")}
        if len(found)==1:remote=next(iter(found))
    if not remote:return []
    data=get(f"https://api4.thetvdb.com/v4/{'series' if kind=='tv' else 'movies'}/{remote}/extended",TVDB_HEADERS) or {}
    return [candidate("tvdb",p.get("image"),p.get("language"),p.get("width"),p.get("height"),p.get("score")) for p in ((data.get("data") or {}).get("artworks") or []) if not p.get("width") or not p.get("height") or abs(float(p["width"])/float(p["height"])-16/9)<.08]
def norm(s):
    return " ".join(re.findall(r"[a-z0-9]+",unicodedata.normalize("NFKD",str(s)).encode("ascii","ignore").decode().lower()))
def matches_title(text,title):
    a=norm(text);b=norm(title)
    if not a or not b:return False
    words=b.split()
    if re.search(r"\b"+re.escape(b)+r"\b",a):return True
    # Match an adjacent OCR word window, not unrelated billing or taglines.
    tokens=a.split()
    if len(b)<6:return False
    for n in range(max(1,len(words)-1),len(words)+2):
        for i in range(len(tokens)-n+1):
            window=" ".join(tokens[i:i+n])
            if SequenceMatcher(None,b,window).ratio()>=.88:return True
    return False
assert matches_title("A NETFLIX SERIES NOBODY WANTS THIS","Nobody Wants This")
assert not matches_title("A NETFLIX SERIES COMING SOON","Nobody Wants This")
def download(u):
    for i in range(4):
        if not safe_url(u):raise ValueError("Unapproved image URL")
        with requests.get(u,timeout=30,stream=True,allow_redirects=False) as r:
            if r.is_redirect:
                u=urljoin(u,r.headers["Location"]);continue
            r.raise_for_status()
            if not r.headers.get("Content-Type","").lower().startswith("image/"):raise ValueError("Not image")
            data=bytearray()
            for chunk in r.iter_content(65536):
                data.extend(chunk)
                if len(data)>28*1024*1024:raise ValueError("Image exceeds size limit")
        im=cv2.imdecode(np.frombuffer(data,dtype=np.uint8),cv2.IMREAD_COLOR)
        if im is None:raise ValueError("Decode failed")
        return im
    raise ValueError("Too many redirects")

# Date policy is independent of the existing v5 image-quality standard.
DATE_POLICY=1
TITLE_POLICY=2
MONTH=r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
DAY=r"(?:0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?"
YEAR=r"(?:19|20)\d{2}"
WEEKDAY=r"(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
PROMO=r"(?:coming|premieres?|premiering|releases?|releasing|opens?|opening|streaming|available|in\s+(?:theat(?:er|re)s|cinemas)|only\s+in|on\s+netflix|starts?|from)"
DATE_PATTERNS=[
    re.compile(r"\b"+MONTH+r"\.?\s+(?:"+YEAR+r"|"+DAY+r")(?:\s*,?\s*"+YEAR+r")?\b",re.I),
    re.compile(r"\b"+DAY+r"\s+"+MONTH+r"\.?(?:\s*,?\s*"+YEAR+r")?\b",re.I),
    re.compile(r"(?<!\d)"+YEAR+r"[-/.](?:0?[1-9]|1[0-2])[-/.](?:0?[1-9]|[12]\d|3[01])(?!\d)"),
    re.compile(r"(?<!\d)(?:0?[1-9]|[12]\d|3[01])\s*[/.-]\s*(?:0?[1-9]|[12]\d|3[01])\s*[/.-]\s*(?:"+YEAR+r"|\d{2})(?!\d)"),
    re.compile(r"\b"+PROMO+r"\b[^\n]{0,35}\b(?:"+YEAR+r"|(?:this|next)\s+(?:"+WEEKDAY+r"|week|month|summer|winter|spring|fall|autumn)|"+WEEKDAY+r"|(?:0?[1-9]|1[0-2])\s*[/.-]\s*(?:0?[1-9]|[12]\d|3[01]))\b",re.I),
    # Common date-only promotional lettering: 12.18, 07/17, 17.07.
    # Require a two-digit second component, and valid month/day bounds.
    re.compile(r"(?<![\w\d])(?:(?:0?[1-9]|1[0-2])\s*[./]\s*(?:0[1-9]|[12]\d|3[01])|(?:0?[1-9]|[12]\d|3[01])\s*[./]\s*(?:0[1-9]|1[0-2]))(?![\w\d])"),
]
def promotional_date(text,title):
    t=unicodedata.normalize("NFKD",str(text)).encode("ascii","ignore").decode().lower()
    # Exempt complete official title phrases, not individual numbers or months.
    words=norm(title).split()
    if words:
        pattern=r"(?<!\w)"+r"[\W_]+".join(re.escape(w) for w in words)+r"(?!\w)"
        # Do not erase a standalone year when it is directly preceded by release language.
        def title_replacement(m):
            if len(words)==1 and words[0].isdigit() and re.search(PROMO+r"\s*$",t[max(0,m.start()-35):m.start()],re.I):
                return m.group(0)
            return " "
        t=re.sub(pattern,title_replacement,t)
    # OCR sometimes splits a month and a date onto separate lines.
    t=re.sub(r"\s+"," ",t)
    for pattern in DATE_PATTERNS:
        match=pattern.search(t)
        if match:return match.group(0)
    return None

for sample,title in [
    ("Coming December 18","Hexed"),("ONLY IN THEATERS JULY 17","Clayface"),
    ("NOVEMBER 2026","The Diplomat"),("STREAMING OCTOBER 24","Silo"),
    ("12/18/2026","The Body"),("2026-12-18","The Body"),("18 DEC","The Body"),
    ("COMING THIS FRIDAY","The Body"),("12.18","The Body"),("PREMIERES 2027","The Body"),
    ("BLADE RUNNER 2049\nONLY IN CINEMAS OCT 6","Blade Runner 2049")]:
    assert promotional_date(sample,title),(sample,title)
for sample,title in [
    ("BLADE RUNNER 2049","Blade Runner 2049"),("28 YEARS LATER","28 Years Later"),
    ("1917","1917"),("FANTASTIC FOUR","Fantastic Four"),("THE 100","The 100"),
    ("JULY 4","July 4"),("2001 A SPACE ODYSSEY","2001: A Space Odyssey"),
    ("SEASON 2","The Rookie"),("RATED 8.5","The Body"),("MAY THE FORCE BE WITH YOU","Star Wars")]:
    assert not promotional_date(sample,title),(sample,title)

def scan_release_date(im,title):
    # Whole image plus overlapping upper/lower panels at higher effective detail.
    # Never limit date recognition to the title's menu-safe area.
    h,w=im.shape[:2]
    views=[(im,2400,"11"),(im[:round(h*.60)],3000,"11"),(im[round(h*.40):],3000,"11")]
    for view,max_width,mode in views:
        if view.shape[1]>max_width:
            scale=max_width/view.shape[1]
            view=cv2.resize(view,None,fx=scale,fy=scale,interpolation=cv2.INTER_AREA)
        ok,buf=cv2.imencode(".png",view)
        if not ok:raise RuntimeError("Date OCR encoding failed")
        result=run_ocr(["tesseract","stdin","stdout","-l","eng","--psm",mode],input=buf.tobytes(),capture_output=True,timeout=30,env={**os.environ,"OMP_THREAD_LIMIT":"1"})
        if result.returncode!=0:raise RuntimeError("Date OCR failed")
        match=promotional_date(result.stdout.decode("utf-8","replace"),title)
        if match:return match
    return None


def fine_detail(im):
    # Evaluate actual image detail at 1920x1080, rather than a small thumbnail.
    gray=cv2.cvtColor(cv2.resize(im,(1920,1080),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2GRAY).astype(np.float32)
    smooth=cv2.GaussianBlur(gray,(3,3),.65)
    low=cv2.GaussianBlur(smooth,(0,0),1.5)
    fine=np.abs(smooth-low)
    gx=cv2.Sobel(smooth,cv2.CV_32F,1,0,ksize=3)/8
    gy=cv2.Sobel(smooth,cv2.CV_32F,0,1,ksize=3)/8
    grad=np.sqrt(gx*gx+gy*gy)
    patches=[]
    for y in range(0,1080,180):
        for x in range(0,1920,240):
            p=gray[y:y+180,x:x+240]
            if float(p.std())<8:continue
            f=float(np.mean(fine[y:y+180,x:x+240]))
            g=float(np.mean(grad[y:y+180,x:x+240]))
            patches.append((f,g))
    if len(patches)<6:return 0.,0.
    detail=float(np.median([f for f,g in patches]))
    coverage=sum(f>=MIN_FINE_DETAIL and g>=2 for f,g in patches)/len(patches)
    return detail,coverage

def visible_title(im,title,zone=SAFE_ZONE,enhance=False):
    # Require prominent, spatially coherent title lettering, not isolated OCR noise.
    h,w=im.shape[:2]
    cw=min(w,round(h*16/9));ch=min(h,round(w*9/16))
    cropped=im[(h-ch)//2:(h-ch)//2+ch,(w-cw)//2:(w-cw)//2+cw]
    x1,y1,x2,y2=zone
    safe=cropped[round(ch*y1):round(ch*y2),round(cw*x1):round(cw*x2)]
    scale=min(1,2200/safe.shape[1])
    if scale<1:safe=cv2.resize(safe,None,fx=scale,fy=scale,interpolation=cv2.INTER_AREA)
    if enhance:
        gray=cv2.cvtColor(safe,cv2.COLOR_BGR2GRAY)
        safe=cv2.createCLAHE(clipLimit=2.0,tileGridSize=(8,8)).apply(gray)
    sh,sw=safe.shape[:2]
    fullw=cw*scale;fullh=ch*scale
    target=norm(title)
    if not target:return None
    short=len(target.replace(" ",""))<=3
    tokens=target.split()
    ok,buf=cv2.imencode(".png",safe)
    if not ok:return None
    evidence=[]
    for mode in ("11","6","12"):
        r=run_ocr(["tesseract","stdin","stdout","-l","eng","--psm",mode,"tsv"],input=buf.tobytes(),capture_output=True,timeout=30,env={**os.environ,"OMP_THREAD_LIMIT":"1"})
        if r.returncode!=0:continue
        lines={}
        for raw in r.stdout.decode("utf-8","replace").splitlines()[1:]:
            a=raw.split("\t",11)
            if len(a)!=12 or a[0]!="5" or not norm(a[11]):continue
            try:
                x,y,bw,bh=map(int,a[6:10]);conf=float(a[10])
                if conf<0 or bw<=0 or bh<=0:continue
            except ValueError:continue
            k=tuple(a[1:5]);lines.setdefault(k,[]).append((norm(a[11]),x,y,bw,bh,conf))
        candidates=[]
        for k,words in lines.items():
            candidates.append(words)
            # Permit stacked title lines in the same OCR block, not unrelated regions.
            same=[v for j,v in lines.items() if j[:3]==k[:3] and j!=k and v[0][2]>words[0][2] and v[0][2]-words[-1][2]<=fullh*.16]
            if not short:
                candidates.extend([words+v for v in same])
                if len(same)>1:candidates.append(words+sum(same,[]))
        found=None
        for words in candidates:
            for start in range(len(words)):
                for end in range(start+1,min(len(words),start+len(tokens)+3)+1):
                    part=words[start:end]
                    recognized=" ".join(p[0] for p in part)
                    if recognized!=target and (short or recognized.replace(" ","")!=target.replace(" ","")):continue
                    if short and (start!=0 or end!=len(words)):continue
                    confidence=sum(p[5] for p in part)/len(part)
                    left=min(p[1] for p in part);right=max(p[1]+p[3] for p in part)
                    top=min(p[2] for p in part);bottom=max(p[2]+p[4] for p in part)
                    width=(right-left)/fullw;height=(bottom-top)/fullh
                    letter_height=max(p[4] for p in part)/fullh
                    if confidence<(75 if short else 65) or min(p[5] for p in part)<40:continue
                    if width<(.025 if short else .075) or letter_height<(.045 if short else .032):continue
                    if right>=sw or bottom>=sh or left<=0 or top<=0:continue
                    found={"confidence":round(confidence,2),"width":round(width,4),"height":round(height,4),"letterHeight":round(letter_height,4),"mode":mode,"box":[round(left/fullw,4),round(top/fullh,4),round(right/fullw,4),round(bottom/fullh,4)]}
                    break
                if found:break
            if found:break
        if found:
            evidence.append(found)
            if not short:return {"passes":1,**found}
            for p in evidence[:-1]:
                if max(abs(a-b) for a,b in zip(p["box"],found["box"]))<.025:
                    return {"passes":2,**found}
    return None

def verify_title(im,title,path):
    manual=user_title_evidence(path,title)
    if manual:return manual
    first=visible_title(im,title)
    if first:return first
    return visible_title(im,title,enhance=True)

def assess(c,title,diagnostic=False):
    path="/"+c["url"].rsplit("/",1)[-1] if c["provider"]=="tmdb" else c["url"]
    reasons=[]
    measurements={}
    def reject():
        print("ARTWORK_REJECTED",json.dumps({"title":title,"provider":c["provider"],
              "path":path,"reasons":reasons,**measurements}),flush=True)
        return None
    if path in REJECTED_PATHS:
        reasons.append("previously_rejected")
        return reject()
    try:
        im=download(c["url"])
    except Exception as exc:
        status=getattr(getattr(exc,"response",None),"status_code",None)
        reasons.append("source_missing" if status in (404,410) else "download_or_decode_error")
        measurements.update({"httpStatus":status,"errorType":type(exc).__name__})
        return reject()
    h,w=im.shape[:2]
    measurements.update({"width":w,"height":h})
    if w<MIN_W or h<MIN_H:reasons.append("below_4k")
    if abs(w/h-16/9)>=.08:reasons.append("wrong_aspect_ratio")
    if reasons:return reject()
    # Match the actual center-cover crop before testing title placement.
    cw=min(w,round(h*16/9));ch=min(h,round(w*9/16))
    ox=(w-cw)//2;oy=(h-ch)//2
    cropped=im[oy:oy+ch,ox:ox+cw]
    scale=min(1,1800/cw)
    thumb=cv2.resize(cropped,None,fx=scale,fy=scale,interpolation=cv2.INTER_AREA) if scale<1 else cropped
    gray=cv2.cvtColor(cv2.resize(thumb,(640,360),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2GRAY)
    sharp=float(cv2.Laplacian(gray,cv2.CV_32F).var())
    measurements["detail"]=round(sharp,2)
    if sharp<MIN_DETAIL:reasons.append("low_overall_detail")
    if reasons and not diagnostic:return reject()
    fine,coverage=fine_detail(cropped)
    measurements.update({"fineDetail":round(fine,4),"detailCoverage":round(coverage,4)})
    if fine<MIN_FINE_DETAIL:reasons.append("low_fine_detail")
    if coverage<MIN_DETAIL_COVERAGE:reasons.append("low_detail_coverage")
    if reasons and not diagnostic:return reject()
    try:
        title_evidence=verify_title(im,title,path)
        if not title_evidence:
            reasons.append("title_not_verified_in_safe_area")
            if diagnostic:
                full=visible_title(im,title,zone=(0,0,1,1))
                if full:
                    measurements["fullFrameTitleBox"]=full["box"]
                    x1,y1,x2,y2=full["box"]
                    sx1,sy1,sx2,sy2=SAFE_ZONE
                    reasons[-1]="title_outside_safe_area" if x1<=sx1 or y1<=sy1 or x2>=sx2 or y2>=sy2 else "title_ocr_crop_mismatch"
    except Exception as exc:
        reasons.append("title_check_error")
        measurements["titleErrorType"]=type(exc).__name__
        title_evidence=None
    if reasons and not diagnostic:return reject()
    try:
        date=scan_release_date(im,title)
        if date:
            reasons.append("printed_release_date")
            measurements["printedDate"]=date
            print(json.dumps({"DATE_REJECTED":path,"title":title,"date":date}),flush=True)
    except Exception as exc:
        reasons.append("date_check_error")
        measurements["dateErrorType"]=type(exc).__name__
    if reasons:return reject()
    # Real original dimensions, then image detail. Never artificially upscale.
    # Prefer native UHD, then resolution and measured detail.
    score=2*min(fine/3,2)+2*coverage+min(math.log1p(sharp)/7,2)+.10*math.log2(w*h)
    return {"path":"/"+c["url"].rsplit("/",1)[-1] if c["provider"]=="tmdb" else c["url"],"provider":c["provider"],"width":w,"height":h,"titleCheck":"ocr-title","titlePolicy":TITLE_POLICY,"titleEvidence":title_evidence,"menuSafe":True,"safeZone":list(SAFE_ZONE),"qualityVersion":QUALITY_VERSION,"dateCheck":DATE_POLICY,"score":round(score,4),"detail":round(sharp,2),"fineDetail":round(fine,4),"detailCoverage":round(coverage,4)}
def lang_rank(c):
    return 2 if c.get("language") in ("en","eng") else 1 if c.get("language") in (None,"","00","null") else 0
def artwork_fingerprint(url):
    # Perceptual hash detects near-identical imagery at different URLs.
    image=download(url)
    gray=cv2.cvtColor(cv2.resize(image,(32,32),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2GRAY).astype(np.float32)
    coeff=cv2.dct(gray)[:8,:8].flatten()[1:]
    return coeff>np.median(coeff)

def eligible_provider_pool(candidates,seen_urls):
    # Count only unique candidates that can meet the file requirements. Actual
    # dimensions and aspect ratio are still verified from the original bytes.
    eligible=[]
    seen=set(seen_urls)
    for c in candidates:
        w,h=c["width"],c["height"]
        if c["url"] in seen or lang_rank(c)<=0:continue
        if (w and w<MIN_W) or (h and h<MIN_H):continue
        if w and h and abs(w/h-16/9)>=.08:continue
        seen.add(c["url"])
        eligible.append(c)
    return eligible

def audit(row,excluded_paths=None,reference_hashes=None,exhaustive=False,candidate_limit=STANDARD_CANDIDATES,diagnostic=False):
    excluded_paths=set(excluded_paths or ())
    reference_hashes=reference_hashes or []
    def alternative(c):
        path="/"+c["url"].rsplit("/",1)[-1] if c["provider"]=="tmdb" else c["url"]
        if path in excluded_paths:return None
        result=assess(c,title,diagnostic=diagnostic)
        if result and reference_hashes:
            fingerprint=artwork_fingerprint(c["url"])
            if any(int(np.count_nonzero(fingerprint!=old))<10 for old in reference_hashes):return None
        return result
    kind,ident=row["media_type"],row["id"];title=row.get("title") or row.get("name") or ""
    key=f"{kind}:{ident}"
    ids=get(f"{TMDB}/{kind}/{ident}/external_ids",HEAD) or {}
    results=[];stats={};native=None;seen_urls=set()
    # Recheck previous high-resolution artwork before exploring alternatives.
    old=LEGACY.get(key,{})
    for field in ("best","native"):
        prev=old.get(field) or {}
        p=prev.get("path","");provider=prev.get("provider")
        url="https://image.tmdb.org/t/p/original"+p if p.startswith("/") else p
        if provider in HOSTS and safe_url(url,provider) and url not in seen_urls:
            seen_urls.add(url)
            try:
                verified=alternative({"url":url,"provider":provider})
                if verified and not any(x["path"]==verified["path"] for x in results):results.append(verified)
            except Exception:pass
    for provider,fn in [("tmdb",lambda:tmdb_gallery(kind,ident)),("tvmaze",lambda:maze_gallery(kind,ids)),("fanart",lambda:fanart_gallery(kind,ident,ids)),("tvdb",lambda:tvdb_gallery(kind,ids))]:
        try:
            candidates=[c for c in fn() if c]
            candidates.sort(key=lambda c:(lang_rank(c),c["width"]*c["height"],c["votes"]),reverse=True)
            # Probe highest-resolution candidates first; all providers are checked.
            pool=eligible_provider_pool(candidates,seen_urls)
            limit=max(100,candidate_limit) if key==PRIORITY_KEY else candidate_limit
            selected=pool if exhaustive else pool[:limit]
            stats[provider]={"discovered":len(candidates),"eligible":len(pool),"unscanned":len(pool)-len(selected),
                             "checked":0,"verified":0,"status":"not applicable" if provider=="tvmaze" and kind=="movie" else "ok"}
            for c in selected:
                seen_urls.add(c["url"])
                stats[provider]["checked"]+=1
                try:
                    verified=alternative(c)
                    if verified:
                        results.append(verified);stats[provider]["verified"]+=1
                except Exception:continue
        except Exception as e:
            stats[provider]={"status":"error: "+type(e).__name__,"discovered":0,"checked":0,"verified":0}
    results.sort(key=lambda c:(c["score"],c["width"]*c["height"],c["detail"],c["path"]),reverse=True)
    native=next((c for c in results if c["provider"]=="tmdb"),None)
    print(json.dumps({"key":key,"title":title,"providers":stats,"best":results[0] if results else None}),flush=True)
    return key,{"title":title,"best":results[0] if results else None,"native":native,"providers":stats,"candidateLimit":candidate_limit,"checkedAt":datetime.now(timezone.utc).isoformat()}
TVDB_HEADERS=None
if TVDB:
    try:
        data={"apikey":TVDB}
        if PIN:data["pin"]=PIN
        r=requests.post("https://api4.thetvdb.com/v4/login",json=data,timeout=25);r.raise_for_status()
        TVDB_HEADERS={"Authorization":"Bearer "+r.json()["data"]["token"],"Accept":"application/json"}
    except Exception:print("TVDB login unavailable",flush=True)
LEGACY=(get(PROD+"apple_tv_titled_landscapes.json") or {}).get("posters",{})
for key,value in (get(PROD+"apple_tv_menu_safe_landscapes.json") or {}).get("posters",{}).items():
    if value.get("native") or value.get("best"):LEGACY[key]=value
# Four independent ranked charts. Interleave rank positions rather than comparing
# trending and popularity scores, which measure different things.
def fetch_chart(spec):
    label,endpoint,kind=spec
    rows=[];seen=set()
    for page in range(1,SCAN_PAGES+1):
        data=get(TMDB+"/"+endpoint,HEAD,{"language":"en-US","page":page}) or {}
        items=data.get("results",[])
        if not items:break
        for row in items:
            ident=row.get("id")
            if not isinstance(ident,int) or ident<=0 or ident in seen:continue
            seen.add(ident)
            rows.append({"id":ident,"media_type":kind,"title":row.get("title") or row.get("name") or "Untitled","release_date":row.get("release_date") or row.get("first_air_date") or "","chart":label,"chartRank":len(rows)+1})
        if page>=data.get("total_pages",SCAN_PAGES):break
    return label,rows

def merge_charts(feeds):
    merged=[];seen=set()
    for i in range(max((len(x) for x in feeds),default=0)):
        for feed in feeds:
            if i>=len(feed):continue
            row=feed[i];key=f"{row['media_type']}:{row['id']}"
            if key in seen:continue
            seen.add(key);merged.append(row)
    return merged

assert [r["id"] for r in merge_charts([[{"id":1,"media_type":"movie"},{"id":3,"media_type":"movie"}],[{"id":2,"media_type":"tv"},{"id":1,"media_type":"movie"}]])]==[1,2,3]
# Use the independent rankings snapshot to avoid duplicate chart API work.
snapshot=get(PROD+"apple_tv_combined_rankings.json")
if snapshot and snapshot.get("schemaVersion")==1 and snapshot.get("scanPages",0)>=SCAN_PAGES and snapshot.get("chart")=="tmdb/combined-trending-popular" and snapshot.get("chartRows") and all(snapshot.get("chartCounts",{}).get(label,0)>0 for label,_,_ in CHARTS):
    rows=snapshot["chartRows"]
    chart_counts=snapshot["chartCounts"]
else:
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        fetched=list(pool.map(fetch_chart,CHARTS))
    chart_counts={label:len(feed) for label,feed in fetched}
    if any(not count for count in chart_counts.values()):
        raise RuntimeError("One or more chart feeds are empty; retaining last valid catalog")
    rows=merge_charts([feed for label,feed in fetched])
rows=eligible_chart_rows(rows)
print("Combined charts:",chart_counts,"unique candidates:",len(rows),flush=True)
def read_published_catalog():
    current=requests.get(API+"/contents/"+FILE,headers=PUB,params={"ref":"main"},timeout=25)
    if current.status_code==404:return None,{"schemaVersion":1,"posters":{}}
    current.raise_for_status()
    old=current.json()
    version=old["sha"]
    content=old.get("content")
    if not content:content=get(API+"/git/blobs/"+version,PUB)["content"]
    data=json.loads(base64.b64decode(content))
    if data.get("schemaVersion")!=1 or not isinstance(data.get("posters"),dict):
        raise RuntimeError("Refusing to overwrite an unexpected Rex catalog schema")
    return version,data

sha,previous=read_published_catalog()
posters=previous["posters"]
publish_base=copy.deepcopy(posters)
for key in EXCLUDED_TITLES:
    posters.pop(key,None)
published_this_batch=False
for entry in posters.values():
    REJECTED_PATHS.update(entry.get("dateRejectedPaths",[]))
for key,value in posters.items():
    if value.get("native") or value.get("best"):LEGACY[key]=value
# Lock verified artwork independent of the textless registry. Retry unresolved titles.
def base_hq(r):
    return bool(r and r.get("path") not in REJECTED_PATHS and r.get("menuSafe") is True and r.get("safeZone")==list(SAFE_ZONE) and r.get("titleCheck")=="ocr-title" and r.get("width",0)>=MIN_W and r.get("height",0)>=MIN_H and abs(r["width"]/r["height"]-16/9)<.08 and r.get("detail",0)>=MIN_DETAIL and r.get("qualityVersion")==QUALITY_VERSION and r.get("fineDetail",0)>=MIN_FINE_DETAIL and r.get("detailCoverage",0)>=MIN_DETAIL_COVERAGE)
def hq(r):
    if not (base_hq(r) and r.get("dateCheck")==DATE_POLICY and r.get("titlePolicy")==TITLE_POLICY):return False
    e=r.get("titleEvidence") or {}
    if e.get("method")=="visual-review":return e.get("reviewed") is True and VISUAL_PILOT_TITLE.get(r["path"])==e.get("title")
    if e.get("method")=="user-visual":return e.get("reviewed") is True and USER_TITLE_REVIEW.get(r["path"])==e.get("title")
    return e.get("confidence",0)>=65 and e.get("width",0)>=.025 and e.get("letterHeight",0)>=.032 and e.get("passes",0)>=1

def compatible(entry):
    best=entry.get("best") or {}
    native=entry.get("native") or {}
    return (hq(best) and best.get("provider")=="tmdb") or (hq(native) and native.get("provider")=="tmdb")
def compatible_legacy(entry):
    r=entry.get("native") or entry.get("best") or {}
    return r.get("provider")=="tmdb" and r.get("width",0)>=MIN_W and r.get("height",0)>=MIN_H and r.get("detail",0)>=MIN_DETAIL

def needs_deep_audit(old):
    if old.get("candidateLimit",24)>=DEEP_CANDIDATES:return False
    limit=old.get("candidateLimit",24)
    return any((p["unscanned"]>0 if isinstance(p.get("unscanned"),int)
                else p.get("checked",0)>=limit and p.get("discovered",0)>p.get("checked",0))
               for p in (old.get("providers") or {}).values())

def audit_candidate_limit(old):
    if needs_deep_audit(old):return DEEP_CANDIDATES
    return max(STANDARD_CANDIDATES,min(DEEP_CANDIDATES,old.get("candidateLimit",STANDARD_CANDIDATES)))

def needs_audit(row):
    old=posters.get(f"{row['media_type']}:{row['id']}",{})
    if old.get("dateRepairPending"):return True
    if compatible(old):return False
    if needs_deep_audit(old):return True
    if any((old.get(field) or {}).get("path") in REJECTED_PATHS for field in ("best","native")):return True
    try:
        last=datetime.fromisoformat(old.get("checkedAt",""))
        if old.get("qualityVersion")==QUALITY_VERSION and (datetime.now(timezone.utc)-last).total_seconds()<3*86400:return False
    except (ValueError,TypeError):pass
    return True
# Publish incremental checkpoints; a long audit must not hide already
# qualified artwork. Separate catalog means earlier sources remain untouched.
def rebase_catalog_records(base,local,remote):
    # Keep concurrently edited records authoritative; replay only the records
    # whose remote copy is unchanged since this process last read/published.
    missing=object()
    merged=dict(remote)
    kept_remote=0
    for key in base.keys() | local.keys():
        before=base.get(key,missing)
        pending=local.get(key,missing)
        if before==pending:continue
        latest=remote.get(key,missing)
        if latest!=before:
            if latest!=pending:kept_remote+=1
            continue
        if pending is missing:merged.pop(key,None)
        else:merged[key]=pending
    return merged,kept_remote

def publish():
    global sha,publish_base,published_this_batch,rows,chart_counts
    if published_this_batch and posters==publish_base:return
    for attempt in range(5):
        out={"schemaVersion":1,"qualityVersion":QUALITY_VERSION,"datePolicy":DATE_POLICY,"titlePolicy":TITLE_POLICY,"safeZone":list(SAFE_ZONE),"minimumWidth":MIN_W,"minimumHeight":MIN_H,"minimumDetail":MIN_DETAIL,"minimumFineDetail":MIN_FINE_DETAIL,"minimumDetailCoverage":MIN_DETAIL_COVERAGE,"scanPages":SCAN_PAGES,"generatedAt":datetime.now(timezone.utc).isoformat(),"chart":"tmdb/combined-trending-popular","chartCounts":chart_counts,"chartRows":rows,"providers":["tmdb","tvdb","fanart","tvmaze"],"posters":posters}
        payload={"message":"Publish independent Apple TV Ultra HQ artwork checkpoint","content":base64.b64encode((json.dumps(out,separators=(",",":"),ensure_ascii=False)+"\n").encode()).decode(),"branch":"main"}
        if sha:payload["sha"]=sha
        response=requests.put(API+"/contents/"+FILE,headers=PUB,json=payload,timeout=60)
        if response.status_code in (409,422) and attempt<4:
            # An unrelated branch write can briefly conflict even when the file
            # SHA is unchanged. When the file did change, replay safe edits.
            time.sleep(min(2**attempt,8))
            latest_sha,latest=read_published_catalog()
            if response.status_code==422 and latest_sha==sha:response.raise_for_status()
            if latest_sha is None and sha is not None:
                raise RuntimeError("Catalog disappeared during publish; no overwrite attempted")
            if latest.get("qualityVersion",0)>QUALITY_VERSION or latest.get("titlePolicy",0)>TITLE_POLICY or latest.get("datePolicy",0)>DATE_POLICY or latest.get("minimumDetail",MIN_DETAIL)<MIN_DETAIL:
                raise RuntimeError("Newer catalog policy detected; no overwrite attempted")
            merged,kept_remote=rebase_catalog_records(publish_base,posters,latest["posters"])
            for entry in latest["posters"].values():
                REJECTED_PATHS.update(entry.get("dateRejectedPaths",[]))
            if latest.get("scanPages",0)>=SCAN_PAGES and latest.get("chartRows") and latest.get("chartCounts"):
                rows,chart_counts=eligible_chart_rows(latest["chartRows"]),latest["chartCounts"]
            sha=latest_sha
            publish_base=copy.deepcopy(latest["posters"])
            posters.clear()
            posters.update(merged)
            for key in EXCLUDED_TITLES:
                posters.pop(key,None)
            print("CATALOG_PUBLISH_RETRY",json.dumps({"attempt":attempt+1,"keptRemoteEdits":kept_remote}),flush=True)
            continue
        response.raise_for_status()
        result=response.json()
        sha=result["content"]["sha"]
        publish_base=copy.deepcopy(posters)
        published_this_batch=True
        print("Published Ultra HQ checkpoint:",result["commit"]["sha"],"compatible:",sum(compatible(v) for v in posters.values()),flush=True)
        return


# Apply requested removals immediately, before any potentially long artwork audits.
if posters!=publish_base:
    publish()


# Recheck existing v5 locks in-place, including titles outside today's charts.
# Preserve the exact clean paths and existing quality measurements.
# Rejected or unscannable records cannot be selected by the old v5 Rex client.
def date_revalidate(task):
    key,title,record=task
    path=record["path"]
    provider=record["provider"]
    url="https://image.tmdb.org/t/p/original"+path if path.startswith("/") else path
    try:
        if not safe_url(url,provider):raise ValueError("Unapproved artwork URL")
        im=download(url)
        evidence=verify_title(im,title,path)
        date=scan_release_date(im,title)
        if date:return key,path,None,"rejected",date
        if not evidence:return key,path,None,"title_unverified","visible title not verified"
        return key,path,{**record,"dateCheck":DATE_POLICY,"titlePolicy":TITLE_POLICY,"titleEvidence":evidence},"clean",None
    except Exception as e:
        return key,path,None,"unreadable",type(e).__name__

tasks={}
for key,entry in posters.items():
    title=entry.get("title") or next((row["title"] for row in rows if key==f"{row['media_type']}:{row['id']}"),"")
    for field in ("best","native"):
        record=entry.get(field) or (entry.get("datePending") or {}).get(field)
        if base_hq(record) and (record.get("dateCheck")!=DATE_POLICY or record.get("titlePolicy")!=TITLE_POLICY or not record.get("titleEvidence")):
            tasks[(key,record["path"])]=(key,title,record)
if tasks:
    counts={"clean":0,"rejected":0,"unreadable":0,"title_unverified":0}
    affected=set()
    print("TITLE_DATE_REAUDIT_START",len(tasks),flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=AUDIT_WORKERS) as pool:
        for key,path,record,status,reason in pool.map(date_revalidate,tasks.values()):
            counts[status]+=1
            entry=posters[key]
            pending=entry.setdefault("datePending",{})
            for field in ("best","native"):
                prior=entry.get(field) or pending.get(field)
                if not prior or prior.get("path")!=path:continue
                entry[field]=record
                pending.pop(field,None)
                if status=="unreadable":pending[field]=prior
                if status=="title_unverified":
                    entry.setdefault("titleReviewPending",{})[field]=prior
            if not pending:entry.pop("datePending",None)
            if status=="rejected":
                REJECTED_PATHS.add(path)
                entry["dateRejectedPaths"]=sorted(set(entry.get("dateRejectedPaths",[]))|{path})
                affected.add(key)
                print(json.dumps({"DATE_LOCK_REJECTED":key,"title":entry.get("title"),"path":path,"date":reason}),flush=True)
            elif status=="unreadable":
                print(json.dumps({"DATE_LOCK_UNREADABLE":key,"path":path,"reason":reason}),flush=True)
            elif status=="title_unverified":
                print(json.dumps({"TITLE_REVIEW_REQUIRED":key,"path":path,"reason":reason}),flush=True)
            if status!="clean" and not compatible(entry):entry["dateRepairPending"]=True
    # A shared artwork path rejected by any scan must not leak through other entries.
    for key,entry in posters.items():
        for field in ("best","native"):
            if (entry.get(field) or {}).get("path") in REJECTED_PATHS:
                entry[field]=None
                if not compatible(entry):entry["dateRepairPending"]=True
        if compatible(entry):entry.pop("dateRepairPending",None)
    print("TITLE_DATE_REAUDIT_RESULT",json.dumps({**counts,"affected_titles":len(affected)}),flush=True)
    publish()


# Explicit user-requested replacements. Never delete a title or alter an
# unaffected lock. The old image remains live if no equally qualified,
# visibly different alternative exists. A successful replacement is locked.
REPLACEMENT_REQUEST="godfather-parasite-v1"
REPLACEMENT_TARGETS={"movie:238":"The Godfather","movie:496243":"Parasite"}

def replace_requested(key,title):
    prior=posters.get(key,{})
    if prior.get("replacementRequest")==REPLACEMENT_REQUEST:
        return key,None,"already attempted"
    if not compatible(prior):
        return key,None,"no current qualified lock"
    paths={record["path"] for field in ("best","native") if (record:=prior.get(field)) and record.get("path")}
    hashes=[]
    for field in ("best","native"):
        record=prior.get(field) or {}
        path=record.get("path")
        if not path:continue
        url="https://image.tmdb.org/t/p/original"+path if path.startswith("/") else path
        if not safe_url(url,record.get("provider")):continue
        try:hashes.append(artwork_fingerprint(url))
        except Exception:pass
    if not hashes:
        return key,None,"original image could not be fingerprinted"
    kind,ident=key.split(":")
    _,candidate=audit({"media_type":kind,"id":int(ident),"title":title},excluded_paths=paths,reference_hashes=hashes,exhaustive=True)
    candidate["qualityVersion"]=QUALITY_VERSION
    if not compatible(candidate):
        return key,{**prior,"replacementRequest":REPLACEMENT_REQUEST,"replacementStatus":"no qualifying alternative","replacementCheckedAt":datetime.now(timezone.utc).isoformat()},"no qualifying alternative; original kept"
    # Require native TMDB fallback to differ too, regardless of external choice.
    if any((candidate.get(field) or {}).get("path") in paths for field in ("best","native")):
        raise RuntimeError("Replacement selected original path")
    candidate["replacementRequest"]=REPLACEMENT_REQUEST
    candidate["replacementStatus"]="replaced"
    candidate["replacementPreviousPaths"]=sorted(paths)
    candidate["replacementCheckedAt"]=datetime.now(timezone.utc).isoformat()
    for field in ("dateRejectedPaths",):
        if prior.get(field):candidate[field]=prior[field]
    return key,candidate,"replaced"

pending_replacements=[(key,title) for key,title in REPLACEMENT_TARGETS.items() if posters.get(key,{}).get("replacementRequest")!=REPLACEMENT_REQUEST and compatible(posters.get(key,{}))]
if pending_replacements:
    print("TARGET_REPLACEMENT_START",json.dumps([key for key,_ in pending_replacements]),flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futures={pool.submit(replace_requested,key,title):key for key,title in pending_replacements}
        for future in concurrent.futures.as_completed(futures):
            try:
                key,value,status=future.result()
                if value is not None:
                    posters[key]=value
                    publish()
                print("TARGET_REPLACEMENT_RESULT",json.dumps({"key":key,"status":status,"best":(posters.get(key,{}).get("best") or {}).get("path"),"native":(posters.get(key,{}).get("native") or {}).get("path")}),flush=True)
            except Exception as exc:
                print("TARGET_REPLACEMENT_ERROR",json.dumps({"key":futures[future],"type":type(exc).__name__}),flush=True)

# One-off audit for the requested titles. Bypass the routine cooldown and
# candidate cap, but keep all quality checks and never overwrite a live lock.
FOCUSED_AUDIT="dec02-four-titles-v1"
FOCUSED_KEYS={"tv:84773","movie:1280115","tv:103540","tv:279246"}
def focused_scan(row,prior):
    return audit(row,excluded_paths=prior.get("dateRejectedPaths",[]),
                 exhaustive=True,diagnostic=True)

focused=[r for r in rows if f"{r['media_type']}:{r['id']}" in FOCUSED_KEYS
         and not compatible(posters.get(f"{r['media_type']}:{r['id']}",{}))
         and posters.get(f"{r['media_type']}:{r['id']}",{}).get("focusedAudit")!=FOCUSED_AUDIT]
if focused:
    focused_changed=False
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futures={}
        for row in focused:
            key=f"{row['media_type']}:{row['id']}"
            futures[pool.submit(focused_scan,row,posters.get(key,{}))]=key
        for future in concurrent.futures.as_completed(futures):
            key=futures[future]
            try:
                _,candidate=future.result()
                prior=posters.get(key,{})
                qualified=compatible(candidate)
                status="qualified" if qualified else "no_qualifying_artwork"
                if not qualified and any(p.get("status","").startswith("error:") for p in candidate["providers"].values()):
                    status="provider_error_will_retry"
                else:
                    value={**prior,**candidate} if qualified else {**prior,"title":candidate["title"]}
                    value.update({"focusedAudit":FOCUSED_AUDIT,"focusedAuditStatus":status,
                                  "focusedAuditAt":datetime.now(timezone.utc).isoformat()})
                    if qualified:
                        value["qualityVersion"]=QUALITY_VERSION
                        value.pop("dateRepairPending",None)
                    posters[key]=value
                    focused_changed=True
                print("FOCUSED_AUDIT_RESULT",json.dumps({"key":key,"title":candidate["title"],
                      "status":status,"providers":candidate["providers"]}),flush=True)
            except Exception as exc:
                print("FOCUSED_AUDIT_ERROR",json.dumps({"key":key,"type":type(exc).__name__}),flush=True)
    if focused_changed:publish()

# One-time recheck of original TMDB files that narrowly missed the old detail
# floor. Confirm each path in its own title's gallery before testing it.
DETAIL_RECHECK_REV="detail-750-v1"
DETAIL_NEAR_MISSES=[
    ["movie:945729","A Haunting in Venice",["/7ztKVM19TvQAsqP11kzAVQ5iBNH.jpg","/qB9wshRySHgN2MibLOlsW6YalqD.jpg"]],
    ["tv:240686","Legend of the Female General",["/haPeSEUetVw3uWJDUGO4u4qCO2Z.jpg","/gkL5XSsuLIia5vDOiC2I1N4fPpR.jpg"]],
    ["tv:81499","A Million Little Things",["/wM9YSdKYabRHEWYjR2yNbjmg7J.jpg","/yfRQmxkp2VbaZpX5r4lHs1HPaHY.jpg"]],
    ["movie:1079091","It Ends with Us",["/tCardHZJBzIeyx2ignXs3Q3WOgF.jpg","/5AibXjcDEWwJl2LQbBBLUnFentK.jpg"]],
    ["movie:49040","The Bourne Legacy",["/gKbCRKm0SMV81u3lJ1FntlawRO5.jpg"]],
    ["movie:426543","The Nutcracker and the Four Realms",["/h8AiSGd3lunBsTLv9BBZz1PNSxW.jpg"]],
    ["movie:97630","Zero Dark Thirty",["/mCQYr5qbSKQUQ54sHn4T9lshMhq.jpg"]],
    ["movie:3049","Ace Ventura: Pet Detective",["/g0bNrSLqc3pxdgeXXEIuqia66Hr.jpg","/rcLl5WitwEJGCuHHbjcM21uRsxd.jpg"]],
    ["movie:1832","Dogma",["/qpR9SIoLnx1NFvVtmxRPNmKKZTu.jpg","/yZBesRy5FPeaFiS8iIIwEWK7YIr.jpg"]],
    ["movie:580175","Another Round",["/6c8AKCXSIIPVgeSmzKygYWCg0wh.jpg"]],
    ["movie:43949","Flipped",["/mYrsFj0AnPY9GxqeWnRMivRVEQj.jpg"]],
    ["movie:1000837","I'm Still Here",["/txuLigJucFLp5c7CTzO6KANCwSE.jpg"]],
    ["tv:2604","The Boondocks",["/7BC6fkd6ldjXFfzV75kzliZXX3S.jpg"]],
    ["tv:1892","The Fresh Prince of Bel-Air",["/a5DqjlKF6gn1V83AuPNUyRov20D.jpg"]],
    ["movie:949423","Pearl",["/zHkkwOUhrt7xLeicLDnByukcpIm.jpg"]],
    ["movie:760329","The Smashing Machine",["/awZZZ0Plmlywwt79ZnL27c1JRak.jpg"]],
    ["tv:29173","House Hunters International",["/1cetNqd1b6LaErJR7nSPVhfFklE.jpg"]],
    ["movie:9021","The Santa Clause 2",["/k7COmdq2qHHAha6LrbfWEbknuey.jpg"]],
    ["movie:2770","American Pie 2",["/sgU7YubDFMosoJQLtcrBCcEG1sq.jpg"]],
    ["movie:184","Jackie Brown",["/iLsVyQwcJclokVB8eYWkWbPh6lW.jpg"]],
    ["movie:539681","DC League of Super-Pets",["/lnY79IAPZgMaVdpmLqbkFiwUbIr.jpg","/tecCZQA0E3qHSPOTUMj3YQniT4.jpg"]],
    ["movie:15080","Only Yesterday",["/l9TLswgdp3pE96zpNcQ2CZmZdS2.jpg"]],
    ["movie:21484","Possession",["/xD4vGvOF5Gfm6aipu1YJv33yeoe.jpg"]],
    ["movie:9679","Gone in Sixty Seconds",["/6OZuVRUxhxoOUPd8ge909V8JdqU.jpg"]],
    ["movie:274167","Daddy's Home",["/dZRX2U7O44CsvCVZgoOovCOZRpT.jpg"]],
    ["movie:520758","Chicken Run: Dawn of the Nugget",["/4myfviyJtIPG1Rb4ccC1LChTL0X.jpg","/rMZMObCQgjzKm8fADWKMWlaV7A7.jpg"]],
    ["movie:535167","The Wandering Earth",["/3PjpT6wBsfXawa1PPTEkYGHRaYs.jpg","/3jKynKnUtRERxBFAcvZ8AvkTo4c.jpg"]],
    ["movie:774752","The Guardians of the Galaxy Holiday Special",["/srAE3DtXy1Fk6lBYr25wgs28ZmW.jpg"]],
    ["movie:138697","Don Jon",["/ngAg1H6ZaDIAdJtbXi6qm3vzcuI.jpg","/ptyJ9og3MI8BcqsYYADxkMpwJmN.jpg"]],
    ["movie:739405","Operation Fortune: Ruse de Guerre",["/fjoUZgtwNie2nMwmNanGFjh3wkY.jpg","/sNnPbPopZxGO3s7Hd5qcqoMyLXl.jpg"]],
    ["tv:71446","Money Heist",["/tIudPXmaWLs7nsgq4xJgfmMtn4o.jpg"]],
    ["tv:59599","Trail of Lies",["/fDpi8OhAkki1z5wH3LVsU7UEDSM.jpg"]],
    ["tv:2391","Tales from the Crypt",["/uJzPix3HlqgAEYJWAiFNDSESOxN.jpg"]],
    ["movie:774370","Dog Man",["/n2xp8qZVXFNI1dWFvoyjaLnPhW4.jpg"]],
    ["movie:375262","The Favourite",["/ekWMoBZ4B9rM60INZEh5FAD2HFR.jpg","/yikCt1ZMQwRV2X8Js4VsFeJ5IC8.jpg","/nWgWoVpeo7GBqnHUXXcaaZUgfI.jpg"]],
    ["tv:3764","Hustle",["/u7BlXWazwRYQbnMTOmDKO6XkqyP.jpg"]],
    ["movie:8856","The Karate Kid Part II",["/4SG1GD3evRbeQiLBGEhqC1PV0xZ.jpg"]],
    ["tv:32815","Raising Hope",["/xXlLNolGH7mOxCDL62ulHOXRpz9.jpg"]],
    ["movie:449176","Love, Simon",["/nJSPkq5dtASykhiYIZhpCX9Zgeq.jpg"]],
    ["movie:496450","Miraculous: Ladybug & Cat Noir, The Movie",["/lxdIso0KshiqJdlKRIP9l8OIyER.jpg"]],
    ["movie:72559","G.I. Joe: Retaliation",["/pEhXq18GVe1dg2ltplcxtGWfSje.jpg"]],
    ["movie:59436","Midnight in Paris",["/10DLFEdFIa6DOBswrWyYRzE1oaW.jpg"]],
    ["movie:385128","F9",["/4epzcO9HGbfc8BUJT0oNkL3rmCO.jpg","/1sy1nHdXTKNU3NjsfqemYAtoa7Y.jpg"]],
    ["tv:94523","Magia Record: Puella Magi Madoka Magica Side Story",["/dSpn0O8RI19SxLBRTUxmVKVi40Y.jpg"]],
    ["tv:10222","The Real Housewives of Orange County",["/sQ2xmICeLZapYJ3pqMVNUOy9As1.jpg","/jTzlpFzVl3mGhzbmeNOURzelJ8w.jpg","/zL3dY1Vilp6bLefWzq8nf5L7Trt.jpg"]],
    ["tv:105971","Star Wars: The Bad Batch",["/4V10OBpGt6nUbl6F9IDj5hdHLg9.jpg"]],
    ["tv:1567","CatDog",["/yKHeZmJTFOp4lbWQE0iRKqKhP5X.jpg","/vfDcQuXRuL5rV1EHmj3H5zl1EFN.jpg"]],
    ["movie:68","Brazil",["/3fMLKb2yfMnXGhkWd695gdrspi8.jpg","/hkOuop9TijBFan9WuJxZS3Jrv7S.jpg"]],
    ["movie:5548","RoboCop",["/hTDAWiohFTwJaKNcCNlsKs64bip.jpg"]],
    ["movie:97020","RoboCop",["/hTDAWiohFTwJaKNcCNlsKs64bip.jpg"]],
    ["movie:11360","Dumbo",["/5tFt6iuGnKapHl5tw0X0cKcnuVo.jpg","/gzdslihiPd1xWidF75XStDHCQVk.jpg"]],
    ["movie:329996","Dumbo",["/5tFt6iuGnKapHl5tw0X0cKcnuVo.jpg","/gzdslihiPd1xWidF75XStDHCQVk.jpg"]],
    ["movie:9387","Conan the Barbarian",["/zLhygImlTD5VmN8TeDFfP2qno3W.jpg"]],
    ["movie:37430","Conan the Barbarian",["/zLhygImlTD5VmN8TeDFfP2qno3W.jpg"]],
    ["movie:1454680","Hugo",["/wM14ZTuZjkWURfDsY8Wf68ZWthk.jpg"]],
    ["movie:44826","Hugo",["/wM14ZTuZjkWURfDsY8Wf68ZWthk.jpg"]],
]
def recheck_detail_near_miss(job):
    key,title,paths=job
    kind,ident=key.split(":")
    wanted=set(paths)
    results=[]
    for c in tmdb_gallery(kind,int(ident)):
        if not c:continue
        path="/"+c["url"].rsplit("/",1)[-1]
        if path not in wanted:continue
        wanted.remove(path)
        found=assess(c,title,diagnostic=True)
        if hq(found):results.append(found)
    return key,title,max(results,key=lambda r:(r["score"],r["detail"],r["path"]),default=None)

# Recheck only the reviewed original TMDB paths for unqualified chart titles.
def recheck_visual_pilot():
    ranked={f"{row['media_type']}:{row['id']}" for row in rows}
    changed=False
    for key,title,path in VISUAL_PILOT_JOBS:
        prior=posters.get(key,{})
        if key not in ranked or compatible(prior) or prior.get("visualPilot")==VISUAL_PILOT_REV:
            continue
        try:
            _,_,native=recheck_detail_near_miss((key,title,[path]))
        except Exception as exc:
            print("VISUAL_PILOT_ERROR",json.dumps({"key":key,"type":type(exc).__name__}),flush=True)
            continue
        value={**prior,"title":title,"visualPilot":VISUAL_PILOT_REV,
               "visualPilotStatus":"qualified" if native else "none_qualified"}
        if native:
            value["native"]=native
            if not hq(value.get("best")):value["best"]=native
            value["qualityVersion"]=QUALITY_VERSION
            value.pop("dateRepairPending",None)
            value.pop("titleReviewPending",None)
        posters[key]=value
        changed=True
        print("VISUAL_PILOT_RESULT",json.dumps({"key":key,"title":title,
              "status":value["visualPilotStatus"],"path":native and native["path"]}),flush=True)
    if changed:publish()
recheck_visual_pilot()

detail_jobs=[job for job in DETAIL_NEAR_MISSES
             if not compatible(posters.get(job[0],{}))
             and posters.get(job[0],{}).get("detailRecheck")!=DETAIL_RECHECK_REV]
if detail_jobs:
    detail_completed=0
    print("DETAIL_RECHECK_START",json.dumps({"titleIds":len(detail_jobs),"cutoff":MIN_DETAIL}),flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        futures={pool.submit(recheck_detail_near_miss,job):job[0] for job in detail_jobs}
        for future in concurrent.futures.as_completed(futures):
            try:
                key,title,native=future.result()
                prior=posters.get(key,{})
                value={**prior,"title":title,"detailRecheck":DETAIL_RECHECK_REV,
                       "detailRecheckAt":datetime.now(timezone.utc).isoformat(),
                       "detailRecheckStatus":"qualified" if native else "none_qualified"}
                if native:
                    value["native"]=native
                    if not hq(value.get("best")):value["best"]=native
                    value["qualityVersion"]=QUALITY_VERSION
                    value.pop("dateRepairPending",None)
                    value.pop("titleReviewPending",None)
                posters[key]=value
                detail_completed+=1
                print("DETAIL_RECHECK_RESULT",json.dumps({"key":key,"title":title,
                      "status":value["detailRecheckStatus"],"path":native and native["path"]}),flush=True)
            except Exception as exc:
                print("DETAIL_RECHECK_ERROR",json.dumps({"key":futures[future],"type":type(exc).__name__}),flush=True)
    if detail_completed:publish()

todo=[r for r in rows if needs_audit(r)]
# Start with known HQ titles for a fast initial safe catalog, then deeper backfill.
def audit_order(row):
    key=f"{row['media_type']}:{row['id']}"
    old=posters.get(key,{})
    # Recover flagged titles first; then explore unseen titles before routine
    # retries of a large exhausted catalog. Rank order remains stable within bands.
    return (not old.get("dateRepairPending"),key!=PRIORITY_KEY,key in posters,
            not compatible_legacy(LEGACY.get(key,{})))
def select_audit_batch(rows,catalog):
    ordered=sorted(rows,key=audit_order)
    def row_key(r):return f"{r['media_type']}:{r['id']}"
    # Reserve part of each batch for previously capped galleries so continuous
    # discovery of unseen titles cannot starve that deeper pass.
    deep=[r for r in ordered if needs_deep_audit(catalog.get(row_key(r),{}))][:DEEP_BATCH_SLOTS]
    reserved={row_key(r) for r in deep}
    return [r for r in ordered if row_key(r) not in reserved][:AUDIT_BATCH_SIZE-len(deep)]+deep

todo=select_audit_batch(todo,posters)
deep_count=sum(needs_deep_audit(posters.get(f"{r['media_type']}:{r['id']}",{})) for r in todo)
print("AUDIT_BATCH",json.dumps({"selected":len(todo),"deep":deep_count,"batch_limit":AUDIT_BATCH_SIZE,"workers":AUDIT_WORKERS}),flush=True)
if not todo and previous.get("qualityVersion")==QUALITY_VERSION and previous.get("titlePolicy")==TITLE_POLICY:
    print("ARTWORK_UNCHANGED: no eligible pending audits",flush=True)
    raise SystemExit(0)

completed=0
def revalidate(row):
    key=f"{row['media_type']}:{row['id']}"
    old=posters.get(key,{})
    if compatible(old):return key,old
    result=dict(old)
    for field in ("best","native"):
        prior=old.get(field) or {}
        path=prior.get("path","");provider=prior.get("provider")
        url="https://image.tmdb.org/t/p/original"+path if path.startswith("/") else path
        result[field]=None
        if provider in HOSTS and safe_url(url,provider):
            try:result[field]=assess({"url":url,"provider":provider},row["title"])
            except Exception:pass
    if compatible(result):
        result["qualityVersion"]=QUALITY_VERSION
        result["checkedAt"]=datetime.now(timezone.utc).isoformat()
        return key,result
    return key,old

locked_rows=[row for row in todo if any((posters.get(f"{row['media_type']}:{row['id']}",{}).get(field) or {}).get("path") for field in ("best","native"))]
with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
    changed=False
    for key,value in pool.map(revalidate,locked_rows):
        if posters.get(key)!=value:
            posters[key]=value
            changed=True
# Publish revalidated locks only when changed.
if changed:publish()
todo=[row for row in todo if needs_audit(row)]
with concurrent.futures.ThreadPoolExecutor(max_workers=AUDIT_WORKERS) as pool:
    futures={pool.submit(audit,row,candidate_limit=audit_candidate_limit(posters.get(f"{row['media_type']}:{row['id']}",{}))):row for row in todo}
    for f in concurrent.futures.as_completed(futures):
        try:
            k,value=f.result()
            value["qualityVersion"]=QUALITY_VERSION
            prior=posters.get(k,{})
            for field in ("dateRejectedPaths","datePending","titleReviewPending","focusedAudit","focusedAuditStatus","focusedAuditAt","detailRecheck","detailRecheckStatus","detailRecheckAt"):
                if prior.get(field):value[field]=prior[field]
            for field in ("best","native"):
                if hq(prior.get(field)):value[field]=prior[field]
            if compatible(value):value.pop("datePending",None)
            posters[k]=value
            completed+=1
            if k==PRIORITY_KEY or completed%12==0 or (compatible(value) and not compatible(prior)):
                publish()
        except Exception as e:
            print("Audit/checkpoint error:",type(e).__name__,flush=True)
publish()
