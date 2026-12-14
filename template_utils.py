import re

from gov_uk_dashboards.template import read_template


def build_index_string() -> str:
    """Return the shared GOV.UK template with the service favicon and app class."""
    template = read_template()
    template, favicon_matches = re.subn(
        r'(<link\s+rel="icon"\s+href=")[^"]+("\s+type="image/x-icon">)',
        r'\1/assets/rebrand/images/favicon.ico\2',
        template,
        count=1,
    )
    if favicon_matches != 1:
        raise ValueError("The GOV.UK page template does not contain its expected favicon link.")

    marker = 'class="govuk-template govuk-template--rebranded"'
    if marker in template:
        return template

    return template.replace(
        "<html ",
        '<html class="govuk-template govuk-template--rebranded" ',
        1,
    )
