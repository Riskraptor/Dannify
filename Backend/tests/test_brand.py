"""Dannify's own name on what the catalogue signs."""

from dannify.brand import about, marked, ours


def test_a_chart_is_dannifys():
    assert ours('Chart \u2022 YouTube Charts') == 'Chart \u2022 Dannify Charts'
    assert ours('YouTube Music') == 'Dannify'


def test_the_line_about_where_a_ranking_comes_from_says_less():
    assert ours("Today's ranking of the hottest songs on YouTube.") == "Today's ranking of the hottest songs."


def test_other_makers_stay_and_nothing_is_nothing():
    assert ours('Sauti Sol') == 'Sauti Sol'
    assert ours(None) == ''


def test_a_list_the_catalogue_signed_is_known():
    assert marked('Chart \u2022 YouTube Charts')
    assert marked('YouTube Music')
    assert not marked('Sauti Sol')
    assert not marked(None)



def test_a_page_about_someone_loses_the_sentences_that_name_it():
    said = "Welcome to the official YouTube channel of Nyashinski. One of Kenya's most celebrated musicians! Subscribe on YouTube Music."
    assert about(said) == "One of Kenya's most celebrated musicians!"


def test_a_page_about_someone_is_otherwise_left_as_it_is():
    assert about('A band from Nairobi.\n\nFormed in 2005.') == 'A band from Nairobi.\n\nFormed in 2005.'
    assert about(None) == ''
    assert about('The official YouTube channel') == ''
