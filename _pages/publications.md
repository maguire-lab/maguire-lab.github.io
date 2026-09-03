---
title: "Maguire Lab - Publications"
layout: textlay
excerpt: "Maguire Lab - Publications."
permalink: /publications/
---

# Publications

This list is generated from our [Google Scholar profile](https://scholar.google.ca/citations?user=rHFCtWwAAAAJ&hl=en); lab members are shown in **bold**.

{% assign highlights = site.data.publist | where: "highlight", true %}
{% if highlights.size > 0 %}
## Selected publications

<ol class="publist publist-highlights">
{% for publi in highlights %}
<li class="publication">
<span class="publication-title">{% if publi.url %}<a href="{{ publi.url }}">{{ publi.title }}</a>{% else %}{{ publi.title }}{% endif %}</span>
<span class="publication-authors">{{ publi.authors | markdownify | remove: '<p>' | remove: '</p>' | strip }}</span>
<span class="publication-meta">{% if publi.venue %}<em>{{ publi.venue }}</em>{% endif %}{% if publi.year %} ({{ publi.year }}){% endif %}{% if publi.citations > 0 %} &middot; {{ publi.citations }} citation{% if publi.citations != 1 %}s{% endif %}{% endif %}</span>
{% if publi.description %}<span class="publication-note">{{ publi.description | markdownify | remove: '<p>' | remove: '</p>' | strip }}</span>{% endif %}
</li>
{% endfor %}
</ol>
{% endif %}

## All publications

{% assign by_year = site.data.publist | group_by: "year" | sort: "name" | reverse %}
{% for group in by_year %}
### {{ group.name }}

<ol class="publist">
{% for publi in group.items %}
<li class="publication">
<span class="publication-title">{% if publi.url %}<a href="{{ publi.url }}">{{ publi.title }}</a>{% else %}{{ publi.title }}{% endif %}</span>
<span class="publication-authors">{{ publi.authors | markdownify | remove: '<p>' | remove: '</p>' | strip }}</span>
<span class="publication-meta">{% if publi.venue %}<em>{{ publi.venue }}</em>{% endif %}{% if publi.citations > 0 %} &middot; {{ publi.citations }} citation{% if publi.citations != 1 %}s{% endif %}{% endif %}</span>
</li>
{% endfor %}
</ol>
{% endfor %}
