---
title: "News"
layout: textlay
excerpt: "News from the Maguire Lab at Dalhousie University."
permalink: /allnews.html
---

# News

<ul class="news-list news-list-full">
{% for article in site.data.news %}
<li class="news-item">
<span class="news-date">{{ article.date }}</span>
<span class="news-headline">{{ article.headline | markdownify | remove: '<p>' | remove: '</p>' | strip }}</span>
</li>
{% endfor %}
</ul>
