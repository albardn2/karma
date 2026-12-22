#!/usr/bin/env python3
"""Builds the Karma Group site with Mr. Nuts as the hero brand.
Writes a fresh site/ folder: static/ (images, fonts) plus the generated pages,
sitemap.xml, robots.txt and llms.txt. site/ is build output and is not committed.
Copy lives here and in pages_content.py. Run from website/:
    python3 src/build.py          # production
    python3 src/build.py --todo   # show red "content needed" tags
"""
import json, os, sys, shutil
from html import escape as e

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'site-preview' if '--preview' in sys.argv else 'site')
SHOW_TODO = '--todo' in sys.argv
# --preview: a shareable review copy in site-preview/ (e.g. a Claude artifact or any
# sub-folder host): relative links, no analytics, no language redirect, noindex.
PREVIEW = '--preview' in sys.argv

SITE_URL = 'https://karma-grp.com'
GA4_ID = 'G-JDQ9FDVTRC'  # paste the GA4 measurement ID (G-XXXXXXX) to switch on analytics + lead-click events
# Official GS1 barcode numbers per flavor id (product structured data only). Never add third-party codes.
GTIN = {  # official GS1 UPC-A (GTIN-12) codes, from the GS1 portal export 2026-12-20
    'p-ketchup': '860015664273',
    'p-salt-vinegar': '860015664242',
    'p-cheese': '860015664235',
    'p-chili-lime': '860015664204',
    'c-cheese': '860015664297',
}
# First visit to the English home page: send Arabic-language browsers to /ar/ once.
# Skips: a saved choice of English, links with a #section or ?query (shared links),
# navigation from inside the site, and crawlers. The saved choice is set in site.js.
LANG_REDIRECT = ("<script>(function(){try{"
  "var n=navigator,s=localStorage.getItem('mrnuts-lang'),l=((n.languages&&n.languages[0])||n.language||'').toLowerCase();"
  "if(location.hash||location.search||/bot|crawl|spider|slurp|lighthouse|preview/i.test(n.userAgent))return;"
  "if(document.referrer&&document.referrer.indexOf(location.origin)===0)return;"
  "if(s==='ar'||(!s&&l.slice(0,2)==='ar'))location.replace('ar/');"
  "}catch(e){}})();</script>")
SHOW_SOCIAL = False  # Instagram section + footer link hidden until the account is ready
INSTAGRAM_URL = 'https://www.instagram.com/karmagroupllc/'  # TEMP: account will be renamed
INSTAGRAM_HANDLE = '@karmagroupllc'           # TEMP: account will be renamed
HASHTAG = {'en': '#CrunchWithMrNuts', 'ar': '#قرمش_مع_مستر_نتس'}  # TODO(content)
EMAIL = 'info@karma-grp.com'
MOBILE = ('+963 991 297 860', '+963991297860')
OFFICE = ('+963 11 635 18 61', '+963116351861')
WHATSAPP = 'https://wa.me/963991297860'

# --- Flavors ---------------------------------------------------------------
# img = 2026 pack front (None = no 2026 pack art yet -> mascot shown, flagged)
# color = signature color; ink = text color that passes WCAG AA on it.
FLAVORS = [
  # coated peanuts (4 flavors on sale)
  dict(id='p-ketchup', line='peanut', img='peanuts-ketchup', color='#b42533', ink='#ffffff',
       name={'en':'Ketchup','ar':'كاتشب'},
       desc={'en':'Sweet, tangy, a little dramatic. Like your little brother.','ar':'حلوة ولاذعة، وفيها شيء من الدراما… تماماً مثل أخيك الصغير.'},
       mood={'en':'Road trip','ar':'رحلة طويلة'}),
  dict(id='p-salt-vinegar', line='peanut', img='peanuts-salt', color='#1da6de', ink='#0f2250',
       name={'en':'Salt & Vinegar','ar':'خل وملح'},
       desc={'en':'Sharp enough to wake you up at 2 a.m.','ar':'حادّة إلى درجة أنها توقظك في الثانية بعد منتصف الليل.'},
       mood={'en':'Study session','ar':'سهرة دراسية'}),
  dict(id='p-cheese', line='peanut', img='peanuts-cheese', color='#dea83f', ink='#1c1a17',
       name={'en':'Cheese','ar':'جبنة'},
       desc={'en':'The crowd favorite. Golden, cheesy, impossible to share fairly.','ar':'المفضّلة لدى الجميع. ذهبية، غنية بالجبنة، ويستحيل تقاسمها بالعدل.'},
       mood={'en':'Movie night','ar':'سهرة فيلم'}),
  dict(id='p-chili-lime', line='peanut', img='peanuts-chill-lemon', color='#9eb046', ink='#1c1a17',
       name={'en':'Chili Lime','ar':'حار وحامض'},
       desc={'en':'Sour first, spicy second, impossible to stop third.','ar':'حامضة أولاً، حارّة ثانياً، ولا يمكن التوقف عنها ثالثاً.'},
       mood={'en':'Match night','ar':'ليلة المباراة'}),
  dict(id='c-bbq', line='corn', img='corn-bbq', color='#6d3d42', ink='#ffffff',
       name={'en':'Barbecue','ar':'باربكيو'},
       desc={'en':'Roasted corn with a smoky grill streak.','ar':'ذرة محمّصة بلمسة مدخّنة من الشواء.'},
       mood={'en':'Gatherings','ar':'التجمّعات'}),
  dict(id='c-cheese', line='corn', img='corn-cheese', color='#ffc830', ink='#1c1a17',
       name={'en':'Cheese','ar':'جبنة'},
       desc={'en':'Corn and cheese. Some things were made for each other.','ar':'ذرة ذهبية بطعم الجبنة الغني، والقرمشة في كل حبّة.'},
       mood={'en':'Movie night','ar':'سهرة فيلم'}),
  dict(id='c-ketchup', line='corn', img='corn-ketchup', color='#db1d32', ink='#ffffff',
       name={'en':'Ketchup','ar':'كاتشب'},
       desc={'en':'Crunchy corn with a red-hot attitude.','ar':'ذرة مقرمشة بمزاج أحمر ناري.'},
       mood={'en':'Match night','ar':'ليلة المباراة'}),
  dict(id='c-salt', line='corn', img='corn-salt', color='#214564', ink='#ffffff',
       name={'en':'Salt','ar':'ملح'},
       desc={'en':'The classic. No drama, just crunch.','ar':'ملح وذرة محمّصة، ولا شيء غير القرمشة.'},
       mood={'en':'Road trip','ar':'رحلة طويلة'}),
]
DEFAULT = 'p-chili-lime'
LINES = {'peanut':{'en':'Crunchy coated peanuts','ar':'فستق مغطّى مقرمش'},
         'corn':{'en':'Crunchy corn','ar':'ذرة مقرمشة'}}

ICONS = {
 'ball':'<svg viewBox="0 0 64 64" fill="none" stroke="currentColor" stroke-width="4" stroke-linejoin="round" aria-hidden="true"><circle cx="32" cy="32" r="26"/><path d="M32 20l10 7-4 12H26l-4-12z"/><path d="M32 20V8M42 27l11-5M38 39l7 10M26 39l-7 10M22 27l-11-5"/></svg>',
 'film':'<svg viewBox="0 0 64 64" fill="none" stroke="currentColor" stroke-width="4" stroke-linejoin="round" aria-hidden="true"><rect x="8" y="24" width="48" height="32" rx="4"/><path d="M8 24l46-12 2 10M20 20l6 8M34 16l6 8M46 13l6 8"/></svg>',
 'car':'<svg viewBox="0 0 64 64" fill="none" stroke="currentColor" stroke-width="4" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="M6 40v-8l6-2 8-12h22l10 12 6 2v8z"/><circle cx="18" cy="42" r="6" fill="currentColor"/><circle cx="46" cy="42" r="6" fill="currentColor"/></svg>',
 'table':'<svg viewBox="0 0 64 64" fill="none" stroke="currentColor" stroke-width="4" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="M6 38h52M12 38l-4 18M52 38l4 18"/><path d="M18 38c0-8 6-12 14-12s14 4 14 12"/><path d="M26 20c0-3 2-4 2-7M36 20c0-3 2-4 2-7"/></svg>',
 'book':'<svg viewBox="0 0 64 64" fill="none" stroke="currentColor" stroke-width="4" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="M32 16c-6-5-14-6-24-5v38c10-1 18 0 24 5 6-5 14-6 24-5V11c-10-1-18 0-24 5z"/><path d="M32 16v38"/></svg>',
}
MOMENTS = [
  dict(icon='ball', fl='p-chili-lime', photo='match',
       photo_alt={'en':'Friends and a younger brother cheering at a football match on TV in a Damascus living room, with Mr. Nuts packs, a bowl of peanuts and tea on the coffee table','ar':'شباب وأخ صغير يشجّعون مباراة كرة قدم على التلفاز في صالون دمشقي، وعلى الطاولة أكياس مستر نتس وصحن فستق وأكواب شاي'},
       title={'en':'Match night','ar':'ليلة المباراة'},
       text={'en':'Ninety minutes, plus stoppage time, plus arguing about the ref. Pack accordingly.','ar':'تسعون دقيقة، ووقت بدل ضائع، ونقاش حول الحكم حتى الصباح. استعدّ جيداً.'}),
  dict(icon='film', fl='p-cheese', photo='movie',
       photo_alt={'en':'Two sisters and their younger brother wrapped in a blanket on floor cushions watching a film, the boy holding a Mr. Nuts Cheese pack','ar':'أختان وأخوهما الصغير ملتفّون ببطانية على الوسائد الأرضية يشاهدون فيلماً، والصبي يمسك كيس مستر نتس بنكهة الجبنة'},
       title={'en':'Movie night','ar':'سهرة فيلم'},
       text={'en':'The plot twist hits harder with a crunch.','ar':'تكون الحبكة أكثر إثارة مع القرمشة.'}),
  dict(icon='car', fl='p-ketchup', photo='roadtrip',
       photo_alt={'en':'A young woman in the passenger seat hands a Mr. Nuts pack to the driver on a sunny highway through dry hills, both laughing','ar':'شابة في المقعد المجاور تناول كيس مستر نتس للسائق على طريق سريع مشمس بين التلال، وكلاهما يضحك'},
       title={'en':'Road trip','ar':'رحلة طويلة'},
       text={'en':'Who\'s on snacks? You are. Don\'t mess this up.','ar':'من المسؤول عن الوجبات الخفيفة؟ أنت. فلا تخذلنا.'}),
  dict(icon='table', fl='c-bbq', photo='gathering',
       photo_alt={'en':'Three generations of a Syrian family laughing together in a living room, with tea, bowls of peanuts and corn, and Mr. Nuts packs across the coffee table','ar':'عائلة سورية من ثلاثة أجيال تضحك معاً في الصالون، وعلى الطاولة شاي وأطباق فستق وذرة وأكياس مستر نتس'},
       title={'en':'Gatherings','ar':'التجمّعات'},
       text={'en':'Put the bowl in the middle. Watch it disappear.','ar':'ضع الطبق في المنتصف، وشاهده يختفي.'}),
  dict(icon='book', fl='p-salt-vinegar', photo='study',
       photo_alt={'en':'A university student stretching at her desk late at night, with a laptop, notes, tea and an open Mr. Nuts Salt & Vinegar pack','ar':'طالبة جامعية تتمطّى عند مكتبها في آخر الليل، وأمامها حاسوب محمول ودفاتر وكوب شاي وكيس مستر نتس بنكهة الخل والملح مفتوح'},
       title={'en':'Study sessions','ar':'سهرة دراسية'},
       text={'en':'Chapter 4 goes down easier with Salt & Vinegar. Probably.','ar':'يصبح الفصل الرابع أسهل مع الخل والملح. على الأرجح.'}),
]

T = {
'en': dict(dir='ltr', other='ar', other_label='عربي', A='/assets/',
  title='Mr. Nuts by Karma Group: Coated Peanuts & Corn, Syria',
  desc='Mr. Nuts crunchy coated peanuts and crunchy corn, made by Karma Group in Damascus. Wholesale, export and private label. Message us on WhatsApp.',
  org_desc='Family-run Syrian manufacturer of coated peanuts and snacks, maker of Mr. Nuts.', byline='Mr. Nuts by Karma Group',
  og_locale='en_US', skip='Skip to content', menu='Menu', home='Karma Group home',
  pr_eyebrow='Our products', pr_h2='Two crunches, eight flavors',
  nav=[('#mrnuts','Mr. Nuts'),('#products','Products'),('#moments','Moments'),('#events','Exhibitions'),('#factory','Our factory')],
  distributor='Become a distributor',
  hero_eyebrow='Mr. Nuts · a Karma Group brand',
  hero_h1='No gathering is complete without <em>Mr.&nbsp;Nuts.</em>',
  hero_ar='ما في لمّة بلا مستر نتس.',
  hero_lead='Crunchy coated peanuts and crunchy corn in loud, happy flavors. Made in Syria by Karma Group, and loved well beyond it.',
  cta1='Meet Mr. Nuts', lineup_alt='The Mr. Nuts 2026 line-up: four crunchy corn packs (Barbecue, Cheese, Ketchup, Salt) and four coated peanut packs (Salt & Vinegar, Chili Lime, Cheese, Ketchup)', lineup_cap='The 2026 line-up. Same guy in the hat, brand-new packs.', cta2='Wholesale inquiries', fl_label='Flavors:',
  badge=('NEW','Crunchy Corn'),
  facts=[('Made in Syria','40,000 sq ft Karma facility'),('Exported worldwide','Middle East · EU · US · Canada'),('100% natural','Ingredients, high in protein'),('Family-run','Syrian snack makers')],
  meet_eyebrow='Our flagship brand', meet_h2='Meet Mr. Nuts',
  meet_sub='The detective in the fedora on every pack. Small, round, and very serious about crunch.',
  meet_h3='He\'s on the case <em>of the missing snack.</em>',
  meet_lead='Spoiler: it was you. It\'s always you.',
  meet_p='Mr. Nuts comes from Syria, where nobody snacks alone, so every bag is made to be shared: a real crunch, bold seasoning and loud flavors.',
  meet_tags=['Made in Syria','Family-run since day one','Bilingual packs'],
  soon='Coming soon: sunflower kernels, dry roasted and coated',
  mascot_alt='Mr. Nuts, a round orange peanut character in a brown fedora, smiling with one eyebrow raised',
  products=[('peanut','4 flavors','Crunchy Coated Peanuts','فستق مغطّى مقرمش','Whole peanuts wrapped in a seasoned, extra-crunchy shell. The product that started it all.','Flavors, sizes and ordering'),
            ('corn','New 2027','Crunchy Corn','ذرة مقرمشة','Corn kernels roasted golden and crunchy, in four flavors. The newest member of the family.','Flavors, sizes and ordering')],
  fl_eyebrow='The flavor wall', fl_h2='Pick your crunch',
  fl_sub='Every flavor has its own color and its own mood. Tap one to meet it.',
  count='{n} flavors', best='Best for', nopack='New pack design coming soon', live='Selected flavor',
  m_eyebrow='Moments', m_h2='Made for the moments that get loud',
  m_sub='Five places a bag of Mr. Nuts belongs. You probably know a few more.', pair='Pair it with',
  ev_eyebrow='Exhibitions', ev_h2='Meet us on the show floor',
  ev_p='Karma Group takes part in regional and international food exhibitions, where we meet buyers, distributors and partners and present the Mr. Nuts range. Visit our booth to sample our products and discuss supply and distribution.',
  ev_cta='Book a meeting at our next exhibition',
  booth_alt='The Mr. Nuts booth at a food exhibition: a navy swirl wall with the mascot, an illuminated wall of flavor boxes, and a counter striped in flavor colors',
  expo_label='Photos from the Mr. Nuts booth',
  vid_alt='Video walk-through of the Mr. Nuts booth at FoodSyria: the fairground flags, the lit flavor wall, visitors tasting at the counter, and the full booth', vid_play='Play video', vid_pause='Pause video',
  shows_label='Recent show', shows=[('FoodSyria','26–28 July 2026')],
  expo=[
    ('team','The Mr. Nuts team setting out packs on the tasting counter, under the lit-up logo and flavor wall','Setting up the counter'),
    ('tasting','Visitors sitting with the team behind the striped tasting counter','Meetings at the booth'),
    ('visitors','A busy crowd of visitors in front of the glowing flavor wall','A full house'),
    ('booth-front','The whole booth from the front: mascot wall, flavor wall and the tasting counter','The full booth'),
    ('booth-side','Side view of the booth with its glass meeting table and the wall of flavor boxes','Room to sit and talk'),
    ('booth-lit','The booth lit up before the doors open','Lights on'),
  ],
  s_eyebrow='Social', s_h2='Show us your crunch',
  s_p='Post your Mr. Nuts moment with our hashtag and you might end up on our page.',
  follow='Follow Mr. Nuts on Instagram',
  b_eyebrow='Where to buy', b_h2='Where to find Mr. Nuts',
  tab1='Syria', tab2='Outside Syria',
  sy_p='Look for the guy in the hat in supermarkets and neighborhood shops across Syria.',
  sy_stores='Stores', sy_apps='Order to your door',
  store='Store name', store_p='City · areas covered', app='Delivery app', app_p='Search "Mr. Nuts" in the app', app_go='Open app',
  ex_p='Mr. Nuts is exported to distributors across the Middle East, the EU, the US and Canada.',
  ex_cards=[('Can\'t find us where you live?','Ask your favorite shop to stock Mr. Nuts. Seriously, it works.'),('Distributor or retailer?','Talk to our trade team about pricing, samples and export documents.')],
  fa_eyebrow='Karma Group', fa_h2='From our factory to your shelf',
  fa_p='A family-run Syrian manufacturer making and exporting nuts and snacks.',
  steps=[('Made in-house','Coating, roasting and seasoning happen in our own 40,000 sq ft plant in Syria.'),('Packed for retail','Bilingual Arabic and English packs with barcodes, ready for supermarket shelves.'),('Shipped worldwide','Wholesale supply to distributors across the Middle East, the EU, the US and Canada.')],
  c_eyebrow='Wholesale & distribution', c_h2='Bring Mr. Nuts to your market',
  c_p='Tell us where you distribute and we\'ll send pricing and samples.',
  wa='Message us on WhatsApp', email='Email', mobile='Mobile', office='Office', copy='Copy', copied='Copied',
  f_about='Karma Group makes the Mr. Nuts range of snacks in Syria.',
  f_brand='Mr. Nuts', f_company='Karma Group', f_links1=[('#mrnuts','Meet Mr. Nuts'),('peanuts','Coated peanuts'),('corn','Crunchy corn'),('#moments','Moments')],
  f_links2=[('wholesale','Wholesale'),('export','Export'),('private','Private label'),('#factory','Our factory'),('#events','Exhibitions')],
  rights='© 2026 Karma Group. All rights reserved.', made='Mr. Nuts is made by Karma Group',
  alt='Mr. Nuts {name} {line} pack',
),
'ar': dict(dir='rtl', other='en', other_label='EN', A='/assets/',
  title='مستر نتس من مجموعة كارما: فستق عبيد مغلّف وذرة مقرمشة',
  desc='فستق عبيد مغلّف وذرة مقرمشة من مستر نتس، من معمل مجموعة كارما في دمشق. بيع بالجملة وتصدير وتصنيع بعلامة خاصة. راسلنا على واتساب.',
  org_desc='شركة سورية عائلية لتصنيع الفستق المغلّف والوجبات الخفيفة، وهي صانعة مستر نتس.', byline='مستر نتس من مجموعة كارما',
  og_locale='ar_SY', skip='تخطَّ إلى المحتوى', menu='القائمة', home='الصفحة الرئيسية لمجموعة كارما',
  pr_eyebrow='منتجاتنا', pr_h2='نوعان من القرمشة وثماني نكهات',
  nav=[('#mrnuts','مستر نتس'),('#products','منتجاتنا'),('#moments','اللحظات'),('#events','المعارض'),('#factory','مصنعنا')],
  distributor='كن موزّعاً',
  hero_eyebrow='مستر نتس · من مجموعة كارما',
  hero_h1='لا يكتمل أي لقاء<br>بدون <em>مستر نتس.</em>',
  hero_ar='No gathering is complete without Mr. Nuts.',
  hero_lead='فستق مغطّى مقرمش وذرة مقرمشة بنكهات جريئة ومزاج مرح. صُنع في سوريا من مجموعة كارما.',
  cta1='تعرّف على مستر نتس', lineup_alt='تشكيلة مستر نتس ٢٠٢٦: أربع أكياس ذرة مقرمشة (باربكيو، جبنة، كاتشب، ملح) وأربع أكياس فستق مغطّى (خل وملح، حار وحامض، جبنة، كاتشب)', lineup_cap='تشكيلة ٢٠٢٦. صاحب القبعة نفسه، بأكياس جديدة.', cta2='للتجّار والموزّعين', fl_label='النكهات:',
  badge=('جديد','ذرة مقرمشة'),
  facts=[('صُنع في سوريا','مصنع كارما بمساحة ٤٠ ألف قدم مربع'),('نصدّر إلى العالم','الشرق الأوسط · أوروبا · أمريكا · كندا'),('مكوّنات طبيعية ١٠٠٪','وغنية بالبروتين'),('شركة عائلية','صنّاع وجبات خفيفة سوريون')],
  meet_eyebrow='علامتنا التجارية الرئيسية', meet_h2='تعرّف على مستر نتس',
  meet_sub='المحقّق صاحب القبعة الذي يظهر على كل كيس. صغير، مستدير، ويأخذ القرمشة على محمل الجد.',
  meet_h3='يحقّق في <em>قضية الوجبة الخفيفة المفقودة.</em>',
  meet_lead='تنبيه: أنت من أكلها. دائماً أنت.',
  meet_p='ينحدر مستر نتس من سوريا، حيث لا يتناول أحد وجبته الخفيفة وحده، ولذلك صُنع كل كيس ليُشارَك: قرمشة حقيقية، وتتبيلة جريئة، ونكهات قويّة.',
  meet_tags=['صُنع في سوريا','شركة عائلية منذ اليوم الأول','أكياس باللغتين العربية والإنكليزية'],
  soon='قريباً: بذور دوّار الشمس، محمّصة ومغطّاة',
  mascot_alt='مستر نتس، حبة فستق برتقالية مستديرة ترتدي قبعة بنّية، يبتسم رافعاً حاجبه',
  products=[('peanut','٤ نكهات','فستق مغطّى مقرمش','Crunchy Coated Peanuts','حبّات فستق كاملة مغلّفة بقشرة متبّلة شديدة القرمشة. المنتج الذي بدأت به الحكاية.','النكهات والأحجام والطلب'),
            ('corn','جديد ٢٠٢٧','ذرة مقرمشة','Crunchy Corn','حبّات ذرة محمّصة ذهبية اللون ومقرمشة، بأربع نكهات. أحدث أفراد العائلة.','النكهات والأحجام والطلب')],
  fl_eyebrow='جدار النكهات', fl_h2='اختر قرمشتك',
  fl_sub='لكل نكهة لونها ومزاجها. اضغط على إحداها لتتعرّف عليها.',
  count='{n} نكهات', best='الأفضل مع', nopack='تصميم الكيس الجديد قريباً', live='النكهة المختارة',
  m_eyebrow='اللحظات', m_h2='صُنع للّحظات التي يعلو فيها الصوت',
  m_sub='خمسة أماكن يليق بها مستر نتس. ولا شكّ أنك تعرف غيرها.', pair='جرّبها مع',
  ev_eyebrow='المعارض', ev_h2='نلتقي بكم في المعارض',
  ev_p='تشارك مجموعة كارما في المعارض الغذائية الإقليمية والدولية، حيث نلتقي بالتجّار والموزّعين والشركاء ونقدّم تشكيلة مستر نتس. زوروا جناحنا لتذوّق منتجاتنا ومناقشة فرص التوريد والتوزيع.',
  ev_cta='احجزوا موعداً في معرضنا القادم',
  booth_alt='جناح مستر نتس في معرض غذائي: جدار كحلي بدوّامات وشخصية مستر نتس، وجدار مضاء بعلب النكهات، وطاولة مخطّطة بألوان النكهات',
  expo_label='صور من جناح مستر نتس',
  vid_alt='فيديو جولة في جناح مستر نتس في معرض FoodSyria: أعلام أرض المعرض، وجدار النكهات المضاء، والزوّار يتذوّقون المنتجات عند الطاولة، والجناح كاملاً', vid_play='شغّل الفيديو', vid_pause='أوقف الفيديو',
  shows_label='آخر معرض', shows=[('FoodSyria','٢٦–٢٨ تموز ٢٠٢٦')],
  expo=[
    ('team','فريق مستر نتس يرتّب الأكياس على طاولة التذوّق، تحت الشعار المضاء وجدار النكهات','تجهيز الطاولة'),
    ('tasting','زوّار يجلسون مع الفريق خلف طاولة التذوّق المخطّطة','اجتماعات في الجناح'),
    ('visitors','حشد من الزوّار أمام جدار النكهات المضاء','الجناح ممتلئ'),
    ('booth-front','الجناح كاملاً من الأمام: جدار الشخصية وجدار النكهات وطاولة التذوّق','الجناح كاملاً'),
    ('booth-side','الجناح من الجانب مع طاولة الاجتماعات الزجاجية وجدار علب النكهات','مساحة للجلوس والحديث'),
    ('booth-lit','الجناح مضاءً قبل افتتاح الأبواب','أضأنا الأنوار'),
  ],
  s_eyebrow='منصّات التواصل', s_h2='شاركنا قرمشتك',
  s_p='انشر لحظتك مع مستر نتس مع الوسم، وقد تظهر على صفحتنا.',
  follow='تابع مستر نتس على إنستغرام',
  b_eyebrow='أين تجدنا', b_h2='أين تجد مستر نتس',
  tab1='سوريا', tab2='خارج سوريا',
  sy_p='ابحث عن صاحب القبعة في المتاجر الكبرى ومحلات الأحياء في كل أنحاء سوريا.',
  sy_stores='المتاجر', sy_apps='اطلبه إلى بابك',
  store='اسم المتجر', store_p='المدينة · المناطق', app='تطبيق توصيل', app_p='ابحث عن «مستر نتس» في التطبيق', app_go='افتح التطبيق',
  ex_p='نصدّر مستر نتس إلى موزّعين في الشرق الأوسط وأوروبا وأمريكا وكندا.',
  ex_cards=[('لم تجدنا في بلدك؟','اطلب من متجرك المفضّل توفير مستر نتس، فهذا يجدي نفعاً.'),('موزّع أو صاحب متجر؟','تواصل مع فريق المبيعات بشأن الأسعار والعيّنات ووثائق التصدير.')],
  fa_eyebrow='مجموعة كارما', fa_h2='من مصنعنا إلى رفّك',
  fa_p='شركة سورية عائلية تصنّع المكسّرات والوجبات الخفيفة وتصدّرها.',
  steps=[('تصنيع داخلي','تتم عمليات التغليف والتحميص والتتبيل كلّها في مصنعنا في سوريا، الذي تبلغ مساحته ٤٠ ألف قدم مربع.'),('تعبئة جاهزة للبيع','أكياس باللغتين العربية والإنكليزية مع باركود، جاهزة لرفوف المتاجر الكبرى.'),('شحن إلى كل أنحاء العالم','توريد بالجملة لموزّعين في الشرق الأوسط وأوروبا وأمريكا وكندا.')],
  c_eyebrow='الجملة والتوزيع', c_h2='أحضر مستر نتس إلى سوقك',
  c_p='أخبرنا أين توزّع، وسنرسل إليك الأسعار والعيّنات.',
  wa='راسلنا على واتساب', email='البريد الإلكتروني', mobile='الهاتف المحمول', office='المكتب', copy='نسخ', copied='تم النسخ',
  f_about='تصنع مجموعة كارما تشكيلة وجبات مستر نتس الخفيفة في سوريا.',
  f_brand='مستر نتس', f_company='مجموعة كارما', f_links1=[('#mrnuts','تعرّف على مستر نتس'),('peanuts','الفستق المغلّف'),('corn','الذرة المقرمشة'),('#moments','اللحظات')],
  f_links2=[('wholesale','البيع بالجملة'),('export','التصدير'),('private','العلامة الخاصة'),('#factory','مصنعنا'),('#events','المعارض')],
  rights='© 2026 مجموعة كارما. جميع الحقوق محفوظة.', made='مستر نتس من إنتاج مجموعة كارما',
  alt='كيس مستر نتس {line} بنكهة {name}',
),
}

ARROW = '<svg class="flip" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6"/></svg>'
FACT_ICONS = [
 '<svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="#16306b" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 21V9l6 4V9l6 4V5h6v16z"/></svg>',
 '<svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="#16306b" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3 3.5 3 14.5 0 18M12 3c-3 3.5-3 14.5 0 18"/></svg>',
 '<svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="#16306b" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 21c-5-3-8-7-8-11a8 8 0 0 1 16 0c0 4-3 8-8 11z"/><path d="M9 11l2 2 4-4"/></svg>',
 '<svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="#16306b" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="8" cy="9" r="4"/><circle cx="16" cy="9" r="4"/><circle cx="12" cy="16" r="4"/></svg>',
]

LAZY='loading="lazy"'
SIZES_SIDE='(min-width: 900px) 150px, 26vw'
LAZY_FAN='loading="lazy" sizes="(min-width: 1000px) 130px, 26vw"'
LAZY_CARD='loading="lazy" sizes="(min-width: 1000px) 170px, 28vw"'
from urllib.parse import quote
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pages_content import PATHS, INNER, UI, P

A = '/assets/'
def todo(x): return f'<span class="todo">{e(x)}</span>'
def flav(i): return next(f for f in FLAVORS if f['id']==i)
def alt(f,L,t): return t['alt'].format(name=f['name'][L], line=LINES[f['line']][L].lower() if L=='en' else LINES[f['line']][L])
def url(L,key): return ('/ar' if L=='ar' else '')+PATHS[key]
def absu(L,key): return SITE_URL+url(L,key)
def wa_link(L,key): return WHATSAPP+'?text='+quote(UI[L]['wa_text'].format(page=UI[L]['page_name'][key]))
def href(L,cur,target):
    """'#anchor' = a section of the home page; any other value = a page key."""
    if target.startswith('#'): return target if cur=='home' else url(L,'home')+target
    return url(L,target)
def pack(name, alt_text, extra=''):
    return (f'<img src="{A}packs/{name}-480.webp" srcset="{A}packs/{name}-240.webp 240w, {A}packs/{name}-480.webp 480w" '
            f'width="480" height="1285" alt="{e(alt_text)}" {extra}>')
FCARD_IMG = 'loading="lazy" sizes="(min-width: 1000px) 150px, 30vw"'
LINE_OF = {'peanuts':'peanut', 'corn':'corn'}
GRAMS = {'peanut':25, 'corn':20}
AR_DIGITS = str.maketrans('0123456789','٠١٢٣٤٥٦٧٨٩')
WA_ICON = ('<svg class="wa-ico" width="22" height="22" viewBox="0 0 24 24" aria-hidden="true">'
    '<path d="M5.64 17.86 3 21l5.2-1.34A9 9 0 1 0 5.64 17.86Z" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linejoin="round"/>'
    '<path transform="translate(6.24 5.74) scale(.48)" fill="currentColor" d="M6.62 10.79c1.44 2.83 3.76 5.14 6.59 6.59l2.2-2.2c.27-.27.67-.36 1.02-.24 1.12.37 2.33.57 3.57.57.55 0 1 .45 1 1V20c0 .55-.45 1-1 1-9.39 0-17-7.61-17-17 0-.55.45-1 1-1h3.5c.55 0 1 .45 1 1 0 1.25.2 2.45.57 3.57.11.35.03.74-.25 1.02l-2.2 2.2z"/></svg>')  # WhatsApp-style glyph: bubble with handset

# --- structured data --------------------------------------------------------
ORG_ID, BRAND_ID, SITE_ID = SITE_URL+'/#org', SITE_URL+'/#mrnuts', SITE_URL+'/#website'
def ld_base(L):
    t=T[L]
    org={"@type":["Organization","LocalBusiness"],"@id":ORG_ID,
         "name":"Karma Group" if L=='en' else 'مجموعة كارما',"alternateName":'مجموعة كارما' if L=='en' else 'Karma Group',
         "url":SITE_URL+'/',"image":SITE_URL+'/assets/og-mr-nuts.jpg',"logo":SITE_URL+'/assets/karma-logo-600.png',"description":t['org_desc'],
         "email":EMAIL,"telephone":MOBILE[1],
         "address":{"@type":"PostalAddress","addressLocality":"Damascus","addressCountry":"SY"},
         "areaServed":{"@type":"Country","name":"Syria"},
         "brand":{"@id":BRAND_ID},
         "contactPoint":[{"@type":"ContactPoint","contactType":"sales","telephone":MOBILE[1],"email":EMAIL,"availableLanguage":["ar","en"]}]}
    brand={"@type":"Brand","@id":BRAND_ID,"name":"Mr. Nuts","alternateName":"مستر نتس","url":SITE_URL+'/',
           "image":SITE_URL+'/assets/mascot-600.webp'}
    site={"@type":"WebSite","@id":SITE_ID,"url":SITE_URL+'/',"name":"Mr. Nuts · Karma Group","inLanguage":["en","ar"],"publisher":{"@id":ORG_ID}}
    return [org,brand,site]
def ld_crumbs(L,key):
    return {"@type":"BreadcrumbList","itemListElement":[
        {"@type":"ListItem","position":1,"name":UI[L]['home'],"item":absu(L,'home')},
        {"@type":"ListItem","position":2,"name":P[key][L]['crumb'],"item":absu(L,key)}]}
def ld_products(L,key):
    line=LINE_OF[key]; g=GRAMS[line]; out=[]
    for f in FLAVORS:
        if f['line']!=line: continue
        slug=f['id'][2:]
        if L=='en':
            name=f"Mr. Nuts {LINES[line]['en']}, {f['name']['en']}, {g} g"
            desc=('Whole peanuts in a seasoned, extra-crunchy coating. 100% natural ingredients, high in protein.' if line=='peanut'
                  else 'Golden roasted crunchy corn. 100% natural ingredients.')
        else:
            name=f"مستر نتس {LINES[line]['ar']}، نكهة {f['name']['ar']}، {str(g).translate(AR_DIGITS)} غراماً"
            desc=('حبّات فستق كاملة بقشرة متبّلة شديدة القرمشة. مكوّنات طبيعية ١٠٠٪، غنية بالبروتين.' if line=='peanut'
                  else 'حبّات ذرة محمّصة ذهبية مقرمشة. مكوّنات طبيعية ١٠٠٪.')
        p={"@type":"Product","@id":absu('en',key)+'#'+slug,"url":absu(L,key)+'#'+slug,"name":name,"description":desc,
           "image":SITE_URL+f"/assets/packs/{f['img']}-480.webp","brand":{"@id":BRAND_ID},"manufacturer":{"@id":ORG_ID},
           "category":LINES[line][L],"weight":{"@type":"QuantitativeValue","value":g,"unitCode":"GRM"},
           "countryOfOrigin":{"@type":"Country","name":"Syria"}}
        if GTIN.get(f['id']): p["gtin12"]=GTIN[f['id']]
        out.append(p)
    return out
def ld_faq(L,key):
    return {"@type":"FAQPage","mainEntity":[{"@type":"Question","name":q,"acceptedAnswer":{"@type":"Answer","text":a}} for q,a in P[key][L]['faq']]}

# --- shared page shell ------------------------------------------------------
def shell(L, key, title, desc, main, ld=(), head_extra='', noindex=False):
    t=T[L]; o=t['other']; ui=UI[L]
    css=open(os.path.join(ROOT,'src','fonts.css'),encoding='utf-8').read()+open(os.path.join(ROOT,'src','site.css'),encoding='utf-8').read()
    twin = url(o, key if key in PATHS else 'home')
    if noindex:
        seo='<meta name="robots" content="noindex">'
    else:
        page_url=absu(L,key)
        seo=(f'<link rel="canonical" href="{page_url}">\n'
             f'<link rel="alternate" hreflang="en" href="{absu("en",key)}">\n'
             f'<link rel="alternate" hreflang="ar" href="{absu("ar",key)}">\n'
             f'<link rel="alternate" hreflang="x-default" href="{absu("en",key)}">\n'
             f'<meta property="og:type" content="website">\n'
             f'<meta property="og:site_name" content="Mr. Nuts · Karma Group">\n'
             f'<meta property="og:title" content="{e(title)}">\n'
             f'<meta property="og:description" content="{e(desc)}">\n'
             f'<meta property="og:url" content="{page_url}">\n'
             f'<meta property="og:image" content="{SITE_URL}/assets/og-mr-nuts.jpg">\n'
             f'<meta property="og:image:width" content="1200">\n<meta property="og:image:height" content="630">\n'
             f'<meta property="og:image:alt" content="{e("Five Mr. Nuts packs in different flavors" if L=="en" else "خمسة أكياس مستر نتس بنكهات مختلفة")}">\n'
             f'<meta property="og:locale" content="{t["og_locale"]}">\n'
             f'<meta property="og:locale:alternate" content="{T[o]["og_locale"]}">\n'
             f'<meta name="twitter:card" content="summary_large_image">')
    redirect = LANG_REDIRECT.replace("location.replace('ar/')", f"location.replace('{url('ar',key)}')") if (L=='en' and not noindex and not PREVIEW) else ''
    fonts = ['baloo-arabic'] if L=='ar' else ['figtree-latin','baloo-latin']
    preload=''.join(f'<link rel="preload" as="font" type="font/woff2" href="{A}fonts/{f}.woff2" crossorigin>' for f in fonts)
    ga=(f'<script async src="https://www.googletagmanager.com/gtag/js?id={GA4_ID}"></script>'
        f"<script>window.dataLayer=window.dataLayer||[];function gtag(){{dataLayer.push(arguments)}}gtag('js',new Date());gtag('config','{GA4_ID}');</script>") if (GA4_ID and not PREVIEW) else ''
    graph=json.dumps({"@context":"https://schema.org","@graph":ld_base(L)+list(ld)},ensure_ascii=False).replace('</','<\\/')
    nav=''.join(f'<a href="{href(L,key,h)}">{e(x)}</a>' for h,x in t['nav'])
    dist_href = '#contact' if key!='404' else href(L,key,'#contact')
    fl1=''.join(f'<a href="{href(L,key,h)}">{e(x)}</a>' for h,x in t['f_links1'])
    fl2=''.join(f'<a href="{href(L,key,h)}">{e(x)}</a>' for h,x in t['f_links2'])
    ig_footer=(f'<a href="{INSTAGRAM_URL}" target="_blank" rel="noopener">Instagram</a>' if SHOW_SOCIAL else '')
    logo_href = '#top' if key=='home' else url(L,'home')
    return f'''<!doctype html>
<html lang="{L}" dir="{t['dir']}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
{redirect}
<title>{e(title)}</title>
{PREVIEW_HEAD if PREVIEW else ''}<meta name="description" content="{e(desc)}">
{seo}
<meta name="theme-color" content="#16306b">
<link rel="icon" type="image/png" href="{A}favicon.png">
<link rel="apple-touch-icon" href="{A}apple-touch-icon.png">
{preload}
{head_extra}
<style>{css}</style>
<script type="application/ld+json">{graph}</script>
{ga}
</head>
<body{' class="show-todo"' if SHOW_TODO else ''}>
<a class="skip" href="#main">{e(t['skip'])}</a>
<header class="site-header">
  <div class="wrap">
    <a class="logo" href="{logo_href}" aria-label="{e(t['home'])}" dir="ltr"><img class="logo-img" src="/assets/karma-logo.svg" width="138" height="44" alt=""></a>
    <nav class="nav" aria-label="{e(t['menu'])}">{nav}</nav>
    <div class="head-actions">
      <a class="lang" href="{twin}" hreflang="{o}" lang="{o}">{t['other_label']}</a>
      <a class="btn btn-gold" href="{dist_href}">{e(t['distributor'])}</a>
      <button class="menu-btn" id="menuBtn" type="button" aria-expanded="false" aria-controls="mobileNav" aria-label="{e(t['menu'])}"><svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M4 7h16M4 12h16M4 17h16"/></svg></button>
    </div>
  </div>
  <nav class="mobile-nav" id="mobileNav" hidden aria-label="{e(t['menu'])}"><div class="wrap">{nav}<a class="btn btn-gold" href="{dist_href}">{e(t['distributor'])}</a></div></nav>
</header>

<main id="main">
{main}
</main>

<footer>
  <div class="wrap">
    <div class="foot-top">
      <div class="about"><span class="logo" dir="ltr"><img class="logo-img" src="/assets/karma-logo.svg" width="138" height="44" alt="Karma Group"></span><p class="byline">{e(t['byline'])}</p><p>{e(t['f_about'])}</p></div>
      <div class="foot-links">
        <div><b>{e(t['f_brand'])}</b>{fl1}{ig_footer}</div>
        <div><b>{e(t['f_company'])}</b>{fl2}<a href="{twin}" hreflang="{o}" lang="{o}">{'العربية' if L=='en' else 'English'}</a></div>
      </div>
    </div>
    <div class="foot-bottom"><span>{e(t['rights'])}</span><span>{e(t['made'])}</span></div>
  </div>
</footer>
<a class="wa-float" href="{e(wa_link(L,key))}" target="_blank" rel="noopener" aria-label="{e(t['wa'])}" title="{e(t['wa'])}">{WA_ICON}</a>
<script src="{A}site.js" defer></script>
</body>
</html>
'''

# --- shared blocks ------------------------------------------------------------
def contact_html(L,key):
    t=T[L]; ui=UI[L]
    ic_mail='<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#16306b" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 7l9 6 9-6"/></svg>'
    ic_ph='<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#16306b" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2"/></svg>'
    def channel(label,shown,val,icon):
        return (f'<div class="channel"><span class="ic">{icon}</span><div class="txt"><small>{e(label)}</small><span dir="ltr">{e(shown)}</span></div>'
                f'<button class="copy" type="button" data-copy="{e(val)}" data-done="{e(t["copied"])}">{e(t["copy"])}</button></div>')
    channels=channel(t['email'],EMAIL,EMAIL,ic_mail)+channel(t['mobile'],MOBILE[0],MOBILE[1],ic_ph)
    links=''.join(f'<a href="{url(L,k)}">{e(h)}</a>' for k,h,_ in ui['link_cards'] if k!=key)
    return f'''<section class="section" id="contact" aria-labelledby="c-h">
  <div class="wrap contact">
    <div class="contact-copy">
      <p class="eyebrow">{e(t['c_eyebrow'])}</p>
      <h2 id="c-h">{e(t['c_h2'])}</h2>
      <p>{e(t['c_p'])}</p>
      <a class="btn wa" href="{e(wa_link(L,key))}" target="_blank" rel="noopener">{WA_ICON}{e(t['wa'])}</a>
      <nav class="buyer-links" aria-label="{e(ui['home_links_label'])}"><b>{e(ui['home_links_label'])}</b>{links}</nav>
    </div>
    <div class="channels">{channels}</div>
  </div>
</section>'''

def cards(L, items, cls=''):
    """items: (page key, heading, text) -> linked cards."""
    return '<ul class="cards link-cards '+cls+'">'+''.join(
        f'<li><a class="card" href="{url(L,k)}"><h3>{e(h)}</h3><p>{e(p)}</p><span class="go">{e(UI[L]["more"])} {ARROW}</span></a></li>' for k,h,p in items)+'</ul>'
def head2(hid, h, p=''):
    para=f'<p>{e(p)}</p>' if p else ''
    return f'<div class="section-head"><div><h2 id="{hid}">{e(h)}</h2></div>{para}</div>'
def spec(rows):
    return '<dl class="spec">'+''.join(f'<div><dt>{e(a)}</dt><dd>{e(b)}</dd></div>' for a,b in rows)+'</dl>'
def steps(rows):
    return '<ol class="steps">'+''.join(f'<li><h3>{e(a)}</h3><p>{e(b)}</p></li>' for a,b in rows)+'</ol>'
def sec(cls, hid, inner):
    return f'<section class="section {cls}" aria-labelledby="{hid}"><div class="wrap">{inner}</div></section>'

def page_hero(L,key,d):
    ui=UI[L]; t=T[L]
    return f'''<section class="page-hero" id="top" aria-labelledby="ph-h">
  <div class="wrap">
    <nav class="crumbs" aria-label="{e('Breadcrumb' if L=='en' else 'مسار التنقّل')}"><ol><li><a href="{url(L,'home')}">{e(ui['home'])}</a></li><li aria-current="page">{e(d['crumb'])}</li></ol></nav>
    <p class="eyebrow">{e(d['eyebrow'])}</p>
    <h1 id="ph-h">{e(d['h1'])}</h1>
    <p class="hero-lead">{e(d['lead'])}</p>
    <div class="hero-ctas"><a class="btn btn-gold" href="{e(wa_link(L,key))}" target="_blank" rel="noopener">{WA_ICON}{e(t['wa'])}</a></div>
  </div>
</section>'''

# --- inner pages --------------------------------------------------------------
def render_inner(L,key):
    t=T[L]; ui=UI[L]; d=P[key][L]; body=[page_hero(L,key,d)]; ld=[ld_crumbs(L,key)]
    if key in ('peanuts','corn'):
        line=LINE_OF[key]
        tiles=''.join(
            f'<li class="fcard" id="{f["id"][2:]}" style="--c:{f["color"]};--i:{f["ink"]}"><div class="fshot">{pack(f["img"], alt(f,L,t), FCARD_IMG)}</div>'
            f'<div class="fbody"><h3>{e(f["name"][L])}</h3><p>{e(f["desc"][L])}</p></div></li>' for f in FLAVORS if f['line']==line)
        body.append(sec('flavor-bg','fl-h', head2('fl-h',d['fl_h'],d['fl_p'])+f'<ul class="fgrid">{tiles}</ul>'))
        body.append(sec('','sp-h', head2('sp-h',d['spec_h'])+spec(d['spec'])))
        body.append(sec('flavor-bg','ln-h', head2('ln-h',ui['links_h'],d['custom_p'])+cards(L,ui['link_cards'])))
        ld+=ld_products(L,key)
    elif key=='wholesale':
        body.append(sec('flavor-bg','or-h', head2('or-h',d['order_h'])+cards(L,ui['product_cards'],'two')))
        body.append(sec('','bk-h', head2('bk-h',d['bulk_h'],d['bulk_p'])))
        body.append(sec('factory','st-h', head2('st-h',d['steps_h'])+steps(d['steps'])))
        body.append(sec('flavor-bg','di-h', head2('di-h',d['dist_h'],d['dist_p'])+f'<a class="btn btn-navy" href="{url(L,"export")}">{e(d["dist_export"])} {ARROW}</a>'))
        faq=''.join(f'<details><summary>{e(q)}</summary><p>{e(a)}</p></details>' for q,a in d['faq'])
        body.append(sec('','fq-h', head2('fq-h',d['faq_h'])+f'<div class="faq">{faq}</div>'))
        ld.append(ld_faq(L,key))
    elif key=='export':
        mk=''.join(f'<li>{e(m)}</li>' for m in d['markets'])
        body.append(sec('flavor-bg','mk-h', head2('mk-h',d['markets_h'],d['markets_p'])+f'<ul class="mkts">{mk}</ul>'))
        body.append(sec('','pd-h', head2('pd-h',d['products_h'])+cards(L,ui['product_cards'],'two')))
        body.append(sec('flavor-bg','sp-h', head2('sp-h',d['spec_h'])+spec(d['spec'])))
        body.append(sec('','dc-h', head2('dc-h',d['docs_h'],d['docs_p'])))
        body.append(sec('factory','st-h', head2('st-h',d['steps_h'])+steps(d['steps'])))
        body.append(sec('flavor-bg','ln-h', head2('ln-h',ui['links_h'])+cards(L,[c for c in ui['link_cards'] if c[0]!=key],'two')))
    elif key=='private':
        body.append(sec('flavor-bg','mk-h', head2('mk-h',d['make_h'])+cards(L,d['make'],'two')))
        body.append(sec('','pk-h', head2('pk-h',d['pack_h'],d['pack_p'])))
        body.append(sec('factory','st-h', head2('st-h',d['steps_h'])+steps(d['steps'])))
        body.append(sec('flavor-bg','ln-h', head2('ln-h',ui['links_h'])+cards(L,[c for c in ui['link_cards'] if c[0]!=key],'two')))
    body.append(contact_html(L,key))
    return shell(L,key,d['title'],d['desc'],'\n'.join(body),ld)

def render_404(L):
    ui=UI[L]
    main=f'''<section class="page-hero nf" id="top" aria-labelledby="ph-h">
  <div class="wrap">
    <img class="nf-face" src="{A}mascot-300.webp" width="300" height="354" alt="">
    <h1 id="ph-h">{e(ui['nf_h1'])}</h1>
    <p class="hero-lead">{e(ui['nf_p'])}</p>
    <div class="hero-ctas"><a class="btn btn-gold" href="{url(L,'home')}">{e(ui['nf_home'])}</a></div>
  </div>
</section>
{sec('flavor-bg','nl-h', '<h2 id="nl-h" class="sr-only">'+e(ui['links_h'])+'</h2>'+cards(L,ui['product_cards']+ui['link_cards']))}'''
    return shell(L,'404',ui['nf_title'],ui['nf_p'],main,noindex=True)

# --- home page ----------------------------------------------------------------
def render_home(L):
    t=T[L]; o=t['other']; d=flav(DEFAULT); ui=UI[L]
    def chips(key):
        return ''.join('<li style="--c:%s">%s</li>' % (x['color'], e(x['name'][L])) for x in FLAVORS if x['line']==key)
    moments=''
    for m in MOMENTS:
        f=flav(m['fl']); ph=m['photo']
        media=(f'<div class="media"><img src="{A}moments/{ph}-900.webp" srcset="{A}moments/{ph}-450.webp 450w, {A}moments/{ph}-900.webp 895w" '
               f'sizes="(min-width: 1000px) 230px, 80vw" width="895" height="1119" alt="{e(m["photo_alt"][L])}" loading="lazy">'
               f'<span class="ic">{ICONS[m["icon"]]}</span></div>')
        moments+=(f'<li class="moment" style="--mc:{f["color"]};--mi:{f["ink"]}">{media}'
                  f'<div class="mbody"><h3>{e(m["title"][L])}</h3><p>{e(m["text"][L])}</p></div></li>')
    facts=''.join(f'<div class="fact">{FACT_ICONS[i]}<div><b>{e(b)}</b><span>{e(s)}</span></div></div>' for i,(b,s) in enumerate(t['facts']))
    products=''
    for key,pill,h,arl,desc,more in t['products']:
        pk='peanuts' if key=='peanut' else 'corn'
        fan=''.join(pack(x['img'], alt(x,L,t), LAZY_FAN) for x in FLAVORS if x['line']==key)
        products+=(f'<article class="product {key}"><div class="product-shot"><div class="fan">{fan}</div></div>'
                   f'<div class="product-body"><span class="pill">{e(pill)}</span><h3>{e(h)}</h3>'
                   f'<p class="desc">{e(desc)}</p><div class="spacer"></div><div class="flist"><b>{e(t["fl_label"])}</b><ul>{chips(key)}</ul></div>'
                   f'<a class="more" href="{url(L,pk)}">{e(more)} {ARROW}</a></div></article>')
    steps_h=''.join(f'<li><h3>{e(h)}</h3><p>{e(p)}</p></li>' for h,p in t['steps'])
    tags=''.join(f'<span class="tag">{e(x)}</span>' for x in t['meet_tags'])
    expo=''.join(f'<li><figure><img src="{A}expo/{s}-450.webp" srcset="{A}expo/{s}-450.webp 450w, {A}expo/{s}-900.webp 900w" sizes="(min-width: 1000px) 230px, 70vw" width="450" height="600" alt="{e(a)}" loading="lazy"></figure></li>' for s,a,c in t['expo'][1:])
    shows=''.join(f'<dd><b>{e(n)}</b> <span>{e(dd)}</span></dd>' for n,dd in t['shows'])
    head_extra=f'<link rel="preload" as="image" href="{A}packs/{d["img"]}-480.webp" imagesrcset="{A}packs/{d["img"]}-240.webp 240w, {A}packs/{d["img"]}-480.webp 480w" imagesizes="(min-width: 900px) 185px, 32vw">'
    main=f'''<section class="hero" id="top" aria-labelledby="hero-h">
  <svg class="hero-swirl" viewBox="0 0 1440 320" preserveAspectRatio="none" aria-hidden="true"><path d="M-40 200 C 260 80, 420 320, 700 160 S 1100 -40, 1480 90" fill="none" stroke="#f2c14e" stroke-width="46" stroke-linecap="round" opacity=".14"/><path d="M-40 260 C 300 160, 480 360, 760 220 S 1160 20, 1480 160" fill="none" stroke="#e8a33a" stroke-width="16" stroke-linecap="round" opacity=".22"/></svg>
  <div class="wrap">
    <div class="hero-copy">
      <p class="eyebrow">{e(t['hero_eyebrow'])}</p>
      <h1 id="hero-h">{t['hero_h1']}</h1>
      <p class="hero-lead">{e(t['hero_lead'])}</p>
      <div class="hero-ctas"><a class="btn btn-gold" href="#mrnuts">{e(t['cta1'])} {ARROW}</a><a class="btn btn-ghost" href="#contact">{e(t['cta2'])}</a></div>
    </div>
    <div class="stage">
      <div class="pk pk-l">{pack('peanuts-cheese-angled', alt(flav('p-cheese'),L,t), 'sizes="'+SIZES_SIDE+'"')}</div>
      <div class="pk pk-r">{pack('corn-bbq-angled', alt(flav('c-bbq'),L,t), 'sizes="'+SIZES_SIDE+'"')}</div>
      <div class="pk pk-c">{pack(d['img'], alt(d,L,t), 'id="heroPack" fetchpriority="high" sizes="(min-width: 900px) 185px, 32vw"')}</div>
      <div class="badge-new"><b>{e(t['badge'][0])}</b><span>{e(t['badge'][1])}</span></div>
    </div>
  </div>
</section>

<div class="facts"><div class="wrap">{facts}</div></div>

<section class="section" id="mrnuts" aria-labelledby="mn-h">
  <div class="wrap">
    <div class="section-head"><div><p class="eyebrow">{e(t['meet_eyebrow'])}</p><h2 id="mn-h">{e(t['meet_h2'])}</h2></div><p>{e(t['meet_sub'])}</p></div>
    <div class="meet-card">
      <div class="meet-pic"><img src="{A}mascot-600.webp" srcset="{A}mascot-300.webp 300w, {A}mascot-600.webp 600w" sizes="(min-width: 900px) 300px, 70vw" width="600" height="707" alt="{e(t['mascot_alt'])}" loading="lazy"></div>
      <div class="meet-body">
        <h3>{t['meet_h3']}</h3>
        <p class="lead">{e(t['meet_lead'])}</p>
        <p>{e(t['meet_p'])}</p>
        <div class="chips-row">{tags}</div>
      </div>
    </div>
  </div>
</section>

<section class="section flavor-bg" id="products" aria-labelledby="pr-h">
  <div class="wrap">
    <div class="section-head"><div><h2 id="pr-h">{e(t['pr_eyebrow'])}</h2></div></div>
    <div class="products">{products}</div>
  </div>
</section>

<section class="section" id="moments" aria-labelledby="m-h">
  <div class="wrap">
    <div class="section-head"><div><p class="eyebrow">{e(t['m_eyebrow'])}</p><h2 id="m-h">{e(t['m_h2'])}</h2></div></div>
    <ul class="moments">{moments}</ul>
  </div>
</section>

<section class="section flavor-bg" id="events" aria-labelledby="ev-h">
  <div class="wrap events">
    <div class="events-copy">
      <p class="eyebrow">{e(t['ev_eyebrow'])}</p>
      <h2 id="ev-h">{e(t['ev_h2'])}</h2>
      <p>{e(t['ev_p'])}</p>
      <dl class="shows"><dt>{e(t['shows_label'])}</dt>{shows}</dl>
      <a class="btn btn-navy" href="#contact">{e(t['ev_cta'])}</a>
    </div>
  </div>
  <div class="wrap"><figure class="expo-video"><video id="boothVid" muted loop playsinline preload="none" width="960" height="540" poster="{A}expo/booth-walkthrough-poster.webp" aria-label="{e(t['vid_alt'])}"><source src="{A}expo/booth-walkthrough-960.mp4" type="video/mp4"></video><button class="vid-toggle" id="vidToggle" type="button" data-play="{e(t['vid_play'])}" data-pause="{e(t['vid_pause'])}" aria-label="{e(t['vid_play'])}"><svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path class="i-play" d="M8 5v14l11-7z" fill="currentColor"/><path class="i-pause" d="M7 5h4v14H7zM13 5h4v14h-4z" fill="currentColor"/></svg></button></figure>
  <ul class="expo" aria-label="{e(t['expo_label'])}">{expo}</ul></div>
</section>

<section class="section factory" id="factory" aria-labelledby="fa-h">
  <div class="wrap">
    <div class="section-head"><div><p class="eyebrow">{e(t['fa_eyebrow'])}</p><h2 id="fa-h">{e(t['fa_h2'])}</h2></div><p>{e(t['fa_p'])}</p></div>
    <ol class="steps">{steps_h}</ol>
  </div>
</section>

{contact_html(L,'home')}'''
    return shell(L,'home',t['title'],t['desc'],main,(),head_extra)

import hashlib, re
_hash_cache={}
def llms_txt():
    """Plain-text site summary for AI assistants (llmstxt.org format). Approved facts only."""
    def pages(L):
        rows=[f"- [{UI[L]['home'] if L=='en' else 'الصفحة الرئيسية'}]({absu(L,'home')}): {T[L]['desc']}"]
        rows+=[f"- [{P[k][L]['crumb']}]({absu(L,k)}): {P[k][L]['desc']}" for k in INNER]
        return '\n'.join(rows)
    return f"""# Karma Group (Mr. Nuts)

> Karma Group is a family-run Syrian food manufacturer based in Damascus. It makes Mr. Nuts crunchy coated peanuts and crunchy corn, and sells wholesale in Syria, exports to distributors, and offers private label production.

Key facts:
- Brand: Mr. Nuts (Arabic: مستر نتس), made by Karma Group (Arabic: مجموعة كارما).
- Factory: a 40,000 sq ft facility in Syria. Coating, roasting and seasoning are done in-house.
- Coated peanuts: whole peanuts in a seasoned, extra-crunchy coating, in Ketchup, Salt & Vinegar, Cheese and Chili Lime. 25 g retail packs, boxes of 24.
- Crunchy corn: golden roasted corn in Barbecue, Cheese, Ketchup and Salt. 20 g retail packs, boxes of 24. On sale now; official launch in 2027.
- Ingredients: 100% natural; the peanuts are high in protein.
- Packs: Arabic and English labels, with barcodes.
- Wholesale: sells directly to shops, roasteries, wholesalers and distributors, and delivers across all of Syria. Roasteries can order bulk packages.
- Export: Mr. Nuts is exported to distributors in the Middle East, the EU, the US and Canada.
- Private label: Karma Group can produce its snacks in a buyer's own branded packaging.
- Prices are not published. Buyers ask on WhatsApp or by email.

## Contact

- WhatsApp and phone: {MOBILE[0]} (https://wa.me/{MOBILE[1].lstrip('+')})
- Email: {EMAIL}
- Website: {SITE_URL}/ (English) and {SITE_URL}/ar/ (Arabic)

## Pages (English)

{pages('en')}

## الصفحات بالعربية

{pages('ar')}
"""

def bust(html):
    """Append ?v=<content hash> to every local asset URL so browsers and CDNs
    never show a stale copy after a file is replaced under the same name."""
    def ver(m):
        url_=m.group(0); rel=re.sub(r'^(\.\./)*','',url_)
        f=os.path.join(OUT,rel)
        if not os.path.isfile(f): return url_
        if f not in _hash_cache:
            _hash_cache[f]=hashlib.md5(open(f,'rb').read()).hexdigest()[:8]
        return f'{url_}?v={_hash_cache[f]}'
    return re.sub(r'(?:\.\./)?assets/[\w./-]+\.(?:webp|png|jpg|svg|js|mp4|woff2)(?![\w?])', ver, html)

PREVIEW_HEAD = ('<meta name="robots" content="noindex, nofollow">\n'
    '<meta name="claude:search" content="Preview of the Karma Group website, maker of Mr. Nuts coated peanuts and crunchy corn in Syria. '
    'Bilingual English and Arabic company site with product, wholesale, export and private label pages. A navy and gold snack brand site with a mascot in a fedora.">\n')

def relativize(rel, html):
    """Preview only: turn root-absolute links (/assets/x, /wholesale/) into paths relative
    to this page, with explicit index.html, so the copy works from any folder."""
    up='../'*rel.count('/') or './'
    def fix(u):
        path,rest=re.match(r'([^?#]*)(.*)',u).groups()
        if path.endswith('/'): path+='index.html'
        return up+path.lstrip('/')+rest
    html=re.sub(r'(href|src|poster)="(/[^"]*)"', lambda m:f'{m[1]}="{fix(m[2])}"', html)
    html=re.sub(r'srcset="([^"]*)"', lambda m:'srcset="'+', '.join(
        (fix(x.strip().split()[0])+' '+' '.join(x.strip().split()[1:])).strip() if x.strip().startswith('/') else x.strip()
        for x in m[1].split(','))+'"', html)
    return html.replace('url(/assets/', 'url('+up+'assets/')

def write(rel, html):
    path=os.path.join(OUT,rel); os.makedirs(os.path.dirname(path),exist_ok=True)
    html=bust(html)
    if PREVIEW: html=relativize(rel, html)
    open(path,'w',encoding='utf-8').write(html); print('wrote',rel,os.path.getsize(path))

def main():
    # Start from a clean output folder so deleted pages or images never linger.
    if os.path.isdir(OUT): shutil.rmtree(OUT)
    shutil.copytree(os.path.join(ROOT,'static'), OUT)
    shutil.copy(os.path.join(ROOT,'src','site.js'), os.path.join(OUT,'assets','site.js'))
    for L in ('en','ar'):
        pre='' if L=='en' else 'ar/'
        write(pre+'index.html', render_home(L))
        for key in INNER:
            write(pre+PATHS[key].strip('/')+'/index.html', render_inner(L,key))
        write(pre+'404.html', render_404(L))
    open(os.path.join(OUT,'llms.txt'),'w',encoding='utf-8').write(llms_txt())
    open(os.path.join(OUT,'robots.txt'),'w').write('User-agent: *\nDisallow: /\n' if PREVIEW else f'User-agent: *\nAllow: /\n\nSitemap: {SITE_URL}/sitemap.xml\n')
    import datetime; today=datetime.date.today().isoformat()
    rows=''
    for key in ['home']+INNER:
        alts=(f'<xhtml:link rel="alternate" hreflang="en" href="{absu("en",key)}"/>'
              f'<xhtml:link rel="alternate" hreflang="ar" href="{absu("ar",key)}"/>'
              f'<xhtml:link rel="alternate" hreflang="x-default" href="{absu("en",key)}"/>')
        for L in ('en','ar'):
            rows+=f'<url><loc>{absu(L,key)}</loc><lastmod>{today}</lastmod>{alts}</url>\n'
    open(os.path.join(OUT,'sitemap.xml'),'w').write('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">\n'+rows+'</urlset>\n')

if __name__=='__main__': main()
